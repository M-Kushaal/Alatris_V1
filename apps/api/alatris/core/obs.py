"""Observability: structured JSON logging, correlation ids, LLM traces, Sentry.

- ``configure_logging`` installs a JSON formatter on the root logger (once).
- ``request_id_var`` / ``task_id_var`` carry correlation ids into every log line.
- ``log_llm_call`` emits one structured trace per model call (route, provider,
  model, tokens, cost, latency) — how spend and quality are watched in early runs.
- ``init_sentry`` is a no-op unless ``sentry-sdk`` is installed AND ``SENTRY_DSN``
  is set, so Sentry stays optional with no hard dependency.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
from typing import Any

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)
task_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("task_id", default=None)

# Standard LogRecord attributes — everything else on a record is a custom extra.
_STD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
    "message",
    "asctime",
    "taskName",
}

_llm_log = logging.getLogger("alatris.llm")
_configured = False


class JsonFormatter(logging.Formatter):
    """Render a log record as a single JSON line with correlation ids + extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        task_id = task_id_var.get()
        if task_id:
            payload["task_id"] = task_id
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                payload.setdefault(key, value)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str | None = None) -> None:
    """Install the JSON formatter on the root logger. Idempotent."""
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level or os.environ.get("LOG_LEVEL", "INFO"))
    _configured = True


def log_llm_call(
    *,
    route: str,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    latency_ms: int,
    ok: bool = True,
    error: str | None = None,
) -> None:
    """Emit one structured LLM-call trace (route/provider/model/tokens/cost/latency)."""
    _llm_log.info(
        "llm_call",
        extra={
            "event": "llm_call",
            "route": route,
            "provider": provider,
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd": round(cost_usd, 6),
            "latency_ms": latency_ms,
            "ok": ok,
            "error": error,
        },
    )


def init_sentry(component: str) -> bool:
    """Initialise Sentry if ``sentry-sdk`` is installed and ``SENTRY_DSN`` is set.

    Returns True when Sentry was initialised. No-op (returns False) otherwise, so
    Sentry is fully optional and never a hard dependency.
    """
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return False
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn,
            release=os.environ.get("RELEASE"),
            environment=os.environ.get("APP_ENV", "development"),
        )
        sentry_sdk.set_tag("component", component)
        return True
    except Exception:  # noqa: BLE001 - never let telemetry setup break startup
        logging.getLogger("alatris").warning("Sentry init skipped (sentry-sdk unavailable)")
        return False
