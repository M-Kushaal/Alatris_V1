"""Health & readiness: real connectivity checks for every active datastore.

``/healthz`` is a liveness/diagnostics probe — always 200, with a per-store
breakdown. ``/readyz`` is the gate the web app and deploys should use — 200 only
when Postgres, Redis, and Qdrant are all reachable, else 503.
"""

from __future__ import annotations

from typing import Annotated, Literal

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.db import get_session
from alatris.core.vectors import qdrant_reachable
from alatris.schemas.health import HealthOut

router = APIRouter(tags=["health"])


async def check_db(session: AsyncSession) -> bool:
    """Return True if ``SELECT 1`` succeeds against the database."""
    try:
        await session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def check_redis() -> bool:
    """Return True if a Redis ``PING`` succeeds.

    Tests override this dependency to use fakeredis so no real server is needed.
    """
    settings = get_settings()
    client: aioredis.Redis = aioredis.from_url(settings.redis_url)
    try:
        await client.ping()
        return True
    except Exception:
        return False
    finally:
        await client.aclose()


def check_qdrant() -> Literal["ok", "error", "skipped"]:
    """Qdrant status: ``skipped`` for the in-memory backend, else ok/error."""
    settings = get_settings()
    if settings.vector_backend != "qdrant":
        return "skipped"
    return "ok" if qdrant_reachable(settings) else "error"


def check_neo4j() -> Literal["ok", "error", "disabled"]:
    """Neo4j status: ``disabled`` unless ``NEO4J_ENABLED``, else ok/error."""
    settings = get_settings()
    if not settings.neo4j_enabled:
        return "disabled"
    try:
        from neo4j import GraphDatabase

        auth = (settings.neo4j_user, settings.neo4j_password) if settings.neo4j_password else None
        driver = GraphDatabase.driver(settings.neo4j_uri, auth=auth)
        try:
            driver.verify_connectivity()
            return "ok"
        finally:
            driver.close()
    except Exception:
        return "error"


@router.get("/healthz", response_model=HealthOut)
async def healthz(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis_ok: Annotated[bool, Depends(check_redis)],
) -> HealthOut:
    """Report per-store connectivity. Always 200, even when degraded."""
    db_ok = await check_db(session)
    qdrant = check_qdrant()
    neo4j = check_neo4j()
    healthy = db_ok and redis_ok and qdrant in ("ok", "skipped") and neo4j in ("ok", "disabled")
    return HealthOut(
        status="ok" if healthy else "degraded",
        db="ok" if db_ok else "error",
        redis="ok" if redis_ok else "error",
        qdrant=qdrant,
        neo4j=neo4j,
    )


@router.get("/readyz")
async def readyz(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis_ok: Annotated[bool, Depends(check_redis)],
) -> JSONResponse:
    """Readiness gate: 200 only when Postgres, Redis, and Qdrant are reachable.

    Neo4j is intentionally excluded — it is a feature-flagged, best-effort
    write-behind store, so it must not block the API from serving queries.
    """
    db_ok = await check_db(session)
    qdrant = check_qdrant()
    redis_status = "ok" if redis_ok else "error"
    checks = {
        "db": "ok" if db_ok else "error",
        "redis": redis_status,
        "qdrant": qdrant,
    }
    ready = db_ok and redis_ok and qdrant in ("ok", "skipped")
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "checks": checks},
    )
