"""Health-check response schema."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthOut(BaseModel):
    """Response body for ``GET /healthz``.

    ``status`` is ``ok`` only when every active store is reachable. ``qdrant`` is
    ``skipped`` when the in-memory backend is configured; ``neo4j`` is ``disabled``
    when ``NEO4J_ENABLED`` is false.
    """

    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    redis: Literal["ok", "error"]
    qdrant: Literal["ok", "error", "skipped"]
    neo4j: Literal["ok", "error", "disabled"]
