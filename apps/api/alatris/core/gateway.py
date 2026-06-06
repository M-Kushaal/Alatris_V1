"""Model gateway abstraction.

The gateway routes inference requests to a provider. In Phase 0 only the
``mock`` mode is implemented; it returns deterministic, network-free canned
responses keyed per route. ``free`` and ``paid`` modes are placeholders that
raise :class:`NotImplementedError`.
"""

from __future__ import annotations

from typing import Any, Literal, get_args

from alatris.core.config import get_settings

Route = Literal[
    "classify",
    "extract",
    "resolve",
    "vision",
    "structured",
    "answer",
    "embed",
    "rerank",
]

ROUTES: tuple[Route, ...] = get_args(Route)

Message = dict[str, Any]

# Deterministic canned responses for mock mode. Returned verbatim (copied) so
# callers cannot mutate the shared constants.
_MOCK_RESPONSES: dict[Route, dict[str, Any]] = {
    "classify": {"item_type": "document", "sub_type": "term_sheet", "data_layer": "primary"},
    "extract": {"fields": {}, "confidence": 1.0},
    "resolve": {"entity_id": None, "matches": []},
    "vision": {"text": "[mock vision]", "regions": []},
    "structured": {"data": {}},
    "answer": {"text": "[mock answer]", "citations": []},
    "embed": {"embedding": [0.0] * 8},
    "rerank": {"scores": []},
}


class RateLimiter:
    """Token-bucket rate-limit placeholder.

    STUB for Phase 0: :meth:`acquire` is a no-op that always permits the call.
    A real implementation would refill ``tokens`` at ``rate`` per second and
    block (or reject) when the bucket is empty. Kept here so call sites can be
    wired now and enforcement added later without signature changes.
    """

    def __init__(self, *, rate: float = 0.0, capacity: int = 0) -> None:
        self.rate = rate
        self.capacity = capacity

    def acquire(self, tokens: int = 1) -> bool:
        """Acquire ``tokens``. No-op placeholder: always returns ``True``."""
        return True


def _copy(value: dict[str, Any]) -> dict[str, Any]:
    """Shallow+nested copy of a canned response so callers can't mutate state."""
    import copy

    return copy.deepcopy(value)


class Gateway:
    """Dispatches inference calls based on :data:`Settings.gateway_mode`."""

    def __init__(self, mode: str | None = None) -> None:
        self.mode = mode or get_settings().gateway_mode
        self.rate_limiter = RateLimiter()

    def complete(self, route: Route, messages: list[Message]) -> dict[str, Any]:
        """Run a completion for ``route``.

        In ``mock`` mode returns a deterministic canned payload (no network).
        ``free``/``paid`` modes are not implemented in Phase 0.
        """
        if route not in ROUTES:
            raise ValueError(f"unknown gateway route: {route!r}")

        self.rate_limiter.acquire()

        if self.mode == "mock":
            return _copy(_MOCK_RESPONSES[route])

        if self.mode in ("free", "paid"):
            raise NotImplementedError(
                f"gateway mode {self.mode!r} is not implemented in Phase 0 "
                f"(only 'mock' is available)"
            )

        raise ValueError(f"unknown gateway mode: {self.mode!r}")


def get_gateway() -> Gateway:
    """Return a :class:`Gateway` configured from settings."""
    return Gateway()
