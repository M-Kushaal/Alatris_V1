"""Backward scan (Phase 3 §2.3).

When an entity is created or confirmed, retroactively connect it to older items
that referenced it vaguely. The scan touches ONLY the ``refs`` vector collection
(never re-reads document content): it embeds the entity, finds nearby unresolved
references, confirms each with the same deterministic scorer, creates retroactive
links under the same thresholds, and removes the matched references from the
active ``refs`` collection.
"""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.vectors import VectorStore, get_ref_vector_store
from alatris.intelligence.resolve import (
    AUTO_THRESHOLD,
    LINK_TYPE_BY_RELATIONSHIP,
    REVIEW_THRESHOLD,
    _ensure_link,
    score_match,
)
from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.pipeline.embed import embed_text
from alatris.workers.celery_app import celery_app

_SCORE_FLOOR = 0.1  # vector similarity floor before scoring a candidate ref
_TOP_K = 20


async def run_backward_scan(
    session: AsyncSession,
    entity_id: str,
    *,
    ref_store: VectorStore | None = None,
) -> int:
    """Retro-link an entity to matching unresolved references. Returns links made."""
    ref_store = ref_store or get_ref_vector_store()
    entity_pk = uuid.UUID(entity_id) if isinstance(entity_id, str) else entity_id
    entity = await session.get(Entity, entity_pk)
    if entity is None:
        return 0

    aliases = list(
        (await session.execute(select(EntityAlias).where(EntityAlias.entity_id == entity_pk)))
        .scalars()
        .all()
    )
    profile = entity.name + " " + " ".join(a.alias_text for a in aliases)
    hits = ref_store.search(embed_text(profile), limit=_TOP_K)

    links_made = 0
    for hit in hits:
        if hit.score < _SCORE_FLOOR:
            continue
        payload = hit.payload
        item_id = uuid.UUID(str(payload["item_id"]))
        confidence, _reason = score_match(
            name=str(payload.get("inferred_name", "")),
            email=str(payload.get("email") or "") or None,
            domain=str(payload.get("domain") or "") or None,
            entity=entity,
            aliases=aliases,
        )
        if confidence < REVIEW_THRESHOLD:
            continue

        relationship = str(payload.get("relationship", "mentions"))
        link_type = LINK_TYPE_BY_RELATIONSHIP.get(relationship, "mentions")
        review_status = "auto" if confidence >= AUTO_THRESHOLD else "pending_review"
        if await _ensure_link(session, item_id, entity_pk, link_type, confidence, review_status):
            links_made += 1

        ref_store.delete_ids([str(hit.id)])
        await _mark_ref_resolved(session, item_id, int(payload["ref_index"]), str(entity_pk))

    return links_made


async def _mark_ref_resolved(
    session: AsyncSession, item_id: uuid.UUID, ref_index: int, entity_id: str
) -> None:
    """Stamp the stored reference resolved (metadata only — not document content)."""
    item = await session.get(Item, item_id)
    if item is None:
        return
    metadata = dict(item.item_metadata or {})
    refs = list(metadata.get("unresolved_refs", []))
    for ref in refs:
        if ref.get("ref_index") == ref_index:
            ref["resolved_entity_id"] = entity_id
    metadata["unresolved_refs"] = refs
    item.item_metadata = metadata
    await session.flush()


_DEBOUNCE_TTL = 600  # seconds: at most one scan per entity per 10 minutes


def _debounced(entity_id: str) -> bool:
    """True if a scan for this entity ran within the debounce window.

    Best-effort via Redis SET NX EX; if Redis is unavailable the scan proceeds
    (correctness over deduplication). Only the worker path debounces — inline
    ingestion calls :func:`run_backward_scan` directly.
    """
    try:  # pragma: no cover - requires a live Redis
        import redis

        from alatris.core.config import get_settings

        client = redis.Redis.from_url(get_settings().redis_url)
        acquired = client.set(f"bscan:{entity_id}", "1", nx=True, ex=_DEBOUNCE_TTL)
        return not acquired
    except Exception:
        return False


async def _scan(entity_id: str) -> int:
    from alatris.core.db import get_sessionmaker

    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        try:
            made = await run_backward_scan(session, entity_id)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    return made


@celery_app.task(name="alatris.backward_scan")  # type: ignore[untyped-decorator]
def backward_scan(entity_id: str) -> int:
    """Celery entry point for the backward scan; returns retro-links created."""
    if _debounced(entity_id):
        return 0
    return asyncio.run(_scan(entity_id))


async def trigger_backward_scan(session: AsyncSession, entity_id: str | uuid.UUID) -> None:
    """Run the backward scan: inline (dev/tests) or enqueue the debounced worker task.

    Inline ingest mode scans directly on the request session; worker mode enqueues
    ``backward_scan.delay(...)`` so the Redis debounce actually engages (instead of
    the inline call that bypasses it). Mirrors ``trigger_refresh``; never raises.
    """
    from alatris.core.config import get_settings

    entity_str = str(entity_id)
    try:
        if get_settings().ingest_mode == "inline":
            await run_backward_scan(session, entity_str)
        else:  # pragma: no cover - requires a broker
            backward_scan.delay(entity_str)
    except Exception:  # pragma: no cover - defensive
        return
