"""Health-check router with real DB and Redis connectivity checks."""

from __future__ import annotations

from typing import Annotated, Literal

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.db import get_session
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


@router.get("/healthz", response_model=HealthOut)
async def healthz(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis_ok: Annotated[bool, Depends(check_redis)],
) -> HealthOut:
    """Report DB and Redis connectivity. Returns 200 even when degraded."""
    db_ok = await check_db(session)
    status: Literal["ok", "degraded"] = "ok" if (db_ok and redis_ok) else "degraded"
    return HealthOut(
        status=status,
        db="ok" if db_ok else "error",
        redis="ok" if redis_ok else "error",
    )
