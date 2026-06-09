"""Spend protection: per-route rate limiting + a daily cost ceiling (Workstream E).

Backed by Redis so limits hold across processes (api + workers) and survive
restarts. Active only when a real gateway mode is configured and Redis is
reachable; it degrades gracefully (fail-open with a logged warning) if Redis is
down, because the provider-side billing cap is the only fully reliable backstop
(see README). The ceiling is enforced on *recorded* spend, so tightly concurrent
calls may overshoot slightly before the next call is refused.

Costs are estimated as ``tokens × per-model price``. Prices are USD per 1M tokens,
overridable per model via env:

    DEFAULT_MODEL_PRICE_INPUT / DEFAULT_MODEL_PRICE_OUTPUT   (fallback)
    MODEL_PRICE_<MODEL>_INPUT / MODEL_PRICE_<MODEL>_OUTPUT   (<MODEL> upper, non-alnum -> _)
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

from alatris.core.config import get_settings

_log = logging.getLogger("alatris.spend")

# Conservative generic default (USD per 1M tokens) when a model price is unset.
_DEFAULT_PRICE_IN = 0.5
_DEFAULT_PRICE_OUT = 1.5
_TTL_SECONDS = 3 * 86_400  # keep daily counters ~3 days for the admin view


class BudgetExceededError(RuntimeError):
    """The daily spend ceiling has been reached; further calls are refused."""


class RateLimitExceeded(RuntimeError):
    """The per-route request rate limit has been exceeded for this minute."""


def _as_float(value: Any) -> float:
    """Coerce a Redis value (bytes/str/None) to float, defaulting to 0.0."""
    if value is None:
        return 0.0
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    try:
        return float(value)
    except (ValueError, TypeError):
        return 0.0


def _model_key(model: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", model.upper()).strip("_")


def _price_for(model: str) -> tuple[float, float]:
    key = _model_key(model)
    default_in = float(os.environ.get("DEFAULT_MODEL_PRICE_INPUT", _DEFAULT_PRICE_IN))
    default_out = float(os.environ.get("DEFAULT_MODEL_PRICE_OUTPUT", _DEFAULT_PRICE_OUT))
    raw_in = os.environ.get(f"MODEL_PRICE_{key}_INPUT")
    raw_out = os.environ.get(f"MODEL_PRICE_{key}_OUTPUT")
    price_in = float(raw_in) if raw_in else default_in
    price_out = float(raw_out) if raw_out else default_out
    return price_in, price_out


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """USD cost estimate for one call given token counts."""
    price_in, price_out = _price_for(model)
    return (prompt_tokens / 1_000_000) * price_in + (completion_tokens / 1_000_000) * price_out


class SpendTracker:
    """Redis-backed daily spend ceiling + per-route fixed-window rate limit."""

    def __init__(self, client: Any | None, *, daily_ceiling_usd: float, rpm_default: int) -> None:
        self._r: Any = client
        self.daily_ceiling = daily_ceiling_usd
        self.rpm_default = rpm_default

    @property
    def enabled(self) -> bool:
        return self._r is not None

    @staticmethod
    def _today() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _route_rpm(self, route: str) -> int:
        raw = os.environ.get(f"ROUTE_{route.upper()}_RPM")
        return int(raw) if raw else self.rpm_default

    # -- enforcement ----------------------------------------------------------

    def enforce(self, route: str) -> None:
        """Refuse the call if over the rate limit or the daily ceiling."""
        if self._r is None:
            return
        self._check_rate(route)
        self._check_budget()

    def _check_rate(self, route: str) -> None:
        rpm = self._route_rpm(route)
        if rpm <= 0:
            return
        minute = int(time.time() // 60)
        key = f"rl:{route}:{minute}"
        try:
            count = self._r.incr(key)
            if count == 1:
                self._r.expire(key, 70)
        except Exception as exc:  # noqa: BLE001 - fail open, log
            _log.warning("rate-limit check skipped (redis error): %s", exc)
            return
        if count > rpm:
            raise RateLimitExceeded(
                f"Rate limit exceeded for route '{route}': {rpm} requests/min. Try again shortly."
            )

    def _check_budget(self) -> None:
        if self.daily_ceiling <= 0:
            return
        spend = self.today_spend()
        if spend >= self.daily_ceiling:
            raise BudgetExceededError(
                f"Daily spend ceiling reached (${self.daily_ceiling:.2f}). "
                "Calls are refused until tomorrow (UTC) or the ceiling is raised."
            )
        if spend >= 0.8 * self.daily_ceiling:
            # Alert condition: spend approaching the daily ceiling.
            _log.warning(
                "spend approaching daily ceiling",
                extra={
                    "event": "spend_alert",
                    "spend_usd": round(spend, 6),
                    "daily_ceiling_usd": self.daily_ceiling,
                },
            )

    # -- recording / reporting ------------------------------------------------

    def today_spend(self) -> float:
        if self._r is None:
            return 0.0
        try:
            value = self._r.get(f"spend:{self._today()}")
        except Exception as exc:  # noqa: BLE001 - fail open, log
            _log.warning("spend read skipped (redis error): %s", exc)
            return 0.0
        return _as_float(value)

    def record(self, route: str, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        """Record the estimated cost of a completed call; return that cost."""
        cost = estimate_cost(model, prompt_tokens, completion_tokens)
        if self._r is None:
            return cost
        day = self._today()
        try:
            self._r.incrbyfloat(f"spend:{day}", cost)
            self._r.expire(f"spend:{day}", _TTL_SECONDS)
            calls_key = f"calls:{day}:{route}"
            self._r.incr(calls_key)
            self._r.expire(calls_key, _TTL_SECONDS)
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log.warning("spend record skipped (redis error): %s", exc)
        return cost

    def route_counts(self) -> dict[str, int]:
        if self._r is None:
            return {}
        day = self._today()
        counts: dict[str, int] = {}
        try:
            for key in self._r.scan_iter(match=f"calls:{day}:*"):
                name = key.decode() if isinstance(key, bytes) else str(key)
                route = name.rsplit(":", 1)[-1]
                counts[route] = int(_as_float(self._r.get(key)))
        except Exception as exc:  # noqa: BLE001
            _log.warning("route counts read skipped (redis error): %s", exc)
        return counts

    def snapshot(self) -> dict[str, Any]:
        """Today's spend, ceiling, and per-route call counts (for the admin view)."""
        return {
            "date": self._today(),
            "spend_usd": round(self.today_spend(), 6),
            "daily_ceiling_usd": self.daily_ceiling,
            "enabled": self.enabled,
            "route_counts": self.route_counts(),
        }


_tracker: SpendTracker | None = None


def get_spend_tracker() -> SpendTracker:
    """Process-wide tracker. Disabled (no Redis client) in mock mode or if Redis
    cannot be created; built lazily and cached.
    """
    global _tracker
    if _tracker is None:
        settings = get_settings()
        client: Any | None = None
        if settings.gateway_mode != "mock":
            try:
                import redis

                client = redis.Redis.from_url(settings.redis_url)
            except Exception as exc:  # noqa: BLE001 - disabled if redis unavailable
                _log.warning("spend tracking disabled (redis unavailable): %s", exc)
                client = None
        _tracker = SpendTracker(
            client,
            daily_ceiling_usd=settings.daily_spend_usd,
            rpm_default=settings.llm_rate_per_min,
        )
    return _tracker


def reset_spend_tracker() -> None:
    """Drop the cached tracker (tests / config changes)."""
    global _tracker
    _tracker = None
