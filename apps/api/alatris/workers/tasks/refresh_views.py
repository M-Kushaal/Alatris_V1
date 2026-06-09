"""Debounced dashboard-view refresh (Phase 5 §2.1).

Triggered whenever an item reaches ``ready`` or a link mutates. Debounced to at
most one rebuild per deal per :data:`_DEBOUNCE_TTL` seconds via Redis ``SET NX
EX`` so a burst of triggers collapses into a single rebuild. A nightly full pass
(:func:`refresh_all_views`) re-derives every deal regardless.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from sqlalchemy import select

from alatris.models.entity import Entity
from alatris.views.refresh import refresh_views
from alatris.workers.celery_app import celery_app

_DEBOUNCE_TTL = 30  # seconds: at most one rebuild per deal per window


def _redis_client() -> Any | None:
    try:  # pragma: no cover - requires the redis package + a live server
        import redis

        from alatris.core.config import get_settings

        return redis.Redis.from_url(get_settings().redis_url)
    except Exception:
        return None


def refresh_is_debounced(
    deal_id: str, *, client: Any | None = None, ttl: int = _DEBOUNCE_TTL
) -> bool:
    """True if a refresh for this deal already ran inside the debounce window.

    Best-effort: if Redis is unavailable the refresh proceeds (correctness over
    deduplication). ``client`` is injectable for tests (e.g. a fakeredis).
    """
    client = client or _redis_client()
    if client is None:
        return False
    try:
        acquired = client.set(f"refresh_views:{deal_id}", "1", nx=True, ex=ttl)
        return not acquired
    except Exception:
        return False


async def trigger_refresh(session: Any, deal_id: str | uuid.UUID) -> None:
    """Refresh a deal's views from a request path.

    Inline ingest mode rebuilds directly on the request session (dev / tests);
    worker mode enqueues the debounced Celery task so a burst collapses into one
    rebuild. Never raises — a dashboard staleness must not fail a mutation.
    """
    from alatris.core.config import get_settings

    deal_uuid = deal_id if isinstance(deal_id, uuid.UUID) else uuid.UUID(deal_id)
    try:
        if get_settings().ingest_mode == "inline":
            await refresh_views(session, deal_uuid)
            # Auto-generate the onboarding summary on first completion (no button).
            from alatris.views.onboarding import ensure_onboarding_summary

            await ensure_onboarding_summary(session, deal_uuid)
        else:  # pragma: no cover - requires a broker
            refresh_views_task.delay(str(deal_uuid))
    except Exception:  # pragma: no cover - defensive
        return


async def _refresh_one(deal_id: str) -> dict[str, int]:
    from alatris.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        try:
            counts = await refresh_views(session, uuid.UUID(deal_id))
            # Auto-generate the onboarding summary on first completion (no button).
            from alatris.views.onboarding import ensure_onboarding_summary

            await ensure_onboarding_summary(session, uuid.UUID(deal_id))
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    return counts


@celery_app.task(name="alatris.refresh_views")  # type: ignore[untyped-decorator]
def refresh_views_task(deal_id: str) -> dict[str, int] | str:
    """Celery entry point: rebuild one deal's views unless debounced."""
    if refresh_is_debounced(deal_id):
        return "debounced"
    return asyncio.run(_refresh_one(deal_id))


async def _refresh_all() -> int:
    from alatris.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        deal_ids = list(
            (await session.execute(select(Entity.id).where(Entity.entity_type == "deal"))).scalars()
        )
        for deal_id in deal_ids:
            await refresh_views(session, deal_id)
        await session.commit()
    return len(deal_ids)


@celery_app.task(name="alatris.refresh_all_views")  # type: ignore[untyped-decorator]
def refresh_all_views() -> int:
    """Nightly full pass: rebuild views for every deal. Returns deals refreshed."""
    return asyncio.run(_refresh_all())
