"""Hybrid retrieval: vector search + structured + keyword legs (Phase 2 §2.2).

Vector leg (Qdrant) finds semantically near chunks; a structured leg pulls every
term-sheet chunk for comparison questions; a keyword leg ILIKEs ``content_text``
for quoted strings and numbers in the question. Legs are merged and deduped by
chunk id; the reranker reorders the union.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.vectors import VectorStore, get_vector_store
from alatris.models.chunk import Chunk
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.pipeline.embed import embed_text

DEAL_LINK_TYPE = "belongs_to_deal"
_KEYWORD_RE = re.compile(r'"([^"]+)"|(\$?\d[\d,.]*%?[a-zA-Z]{0,2})|([A-Z][A-Za-z]{2,})')
_MAX_KEYWORDS = 6


@dataclass
class RetrievedChunk:
    """A chunk retrieved for answering, with everything needed to cite it."""

    chunk_id: str
    item_id: str
    text: str
    section_path: str | None
    item_type: str
    sub_type: str | None
    data_layer: str
    file_name: str | None
    item_ts: datetime | None
    score: float


def _to_chunk(chunk: Chunk, item: Item, score: float) -> RetrievedChunk:
    metadata = item.item_metadata or {}
    return RetrievedChunk(
        chunk_id=str(chunk.id),
        item_id=str(item.id),
        text=chunk.chunk_text,
        section_path=chunk.section_path,
        item_type=item.item_type,
        sub_type=item.sub_type,
        data_layer=item.data_layer,
        file_name=metadata.get("file_name"),
        item_ts=item.item_ts,
        score=score,
    )


def _deal_join(deal_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        select(Chunk, Item)
        .join(Item, Item.id == Chunk.item_id)
        .join(
            ItemEntityLink,
            and_(
                ItemEntityLink.item_id == Item.id,
                ItemEntityLink.entity_id == deal_id,
                ItemEntityLink.link_type == DEAL_LINK_TYPE,
            ),
        )
    )


def _keywords(question: str) -> list[str]:
    out: list[str] = []
    for quoted, number, word in _KEYWORD_RE.findall(question):
        token = quoted or number or word
        if token and token not in out:
            out.append(token)
    return out[:_MAX_KEYWORDS]


def _entity_item_clause(entity_id: str):  # type: ignore[no-untyped-def]
    """A clause restricting items to those linked to ``entity_id`` (non-deal links)."""
    entity_uuid = uuid.UUID(entity_id)
    return Item.id.in_(
        select(ItemEntityLink.item_id).where(
            ItemEntityLink.entity_id == entity_uuid,
            ItemEntityLink.link_type != DEAL_LINK_TYPE,
        )
    )


async def hybrid_retrieve(
    session: AsyncSession,
    deal_id: str,
    question: str,
    *,
    intent: str | None = None,
    limit: int = 20,
    item_type: str | None = None,
    sub_type: str | None = None,
    data_layer: str | None = None,
    entity_id: str | None = None,
    vectors: VectorStore | None = None,
) -> list[RetrievedChunk]:
    """Embed + vector-search, then add structured and keyword legs; merge/dedupe.

    When ``entity_id`` is given, every leg is scoped to items linked to that
    entity (vector leg via the chunk-payload ``entity_ids``, SQL legs via the
    item-entity link table).
    """
    store = vectors or get_vector_store()
    deal_uuid = uuid.UUID(deal_id)
    entity_clause = _entity_item_clause(entity_id) if entity_id else None

    by_id: dict[str, RetrievedChunk] = {}

    # Vector leg.
    hits = store.search(
        embed_text(question),
        deal_id=deal_id,
        limit=limit,
        item_type=item_type,
        sub_type=sub_type,
        data_layer=data_layer,
        entity_ids=[entity_id] if entity_id else None,
    )
    if hits:
        score_by_id = {hit.id: hit.score for hit in hits}
        chunk_uuids = [uuid.UUID(hit.id) for hit in hits]
        rows = (await session.execute(_deal_join(deal_uuid).where(Chunk.id.in_(chunk_uuids)))).all()
        for chunk, item in rows:
            by_id[str(chunk.id)] = _to_chunk(chunk, item, score_by_id.get(str(chunk.id), 0.0))

    # Structured leg: comparison questions see every term sheet.
    if intent == "comparison":
        stmt = _deal_join(deal_uuid).where(Item.sub_type == "term_sheet")
        if entity_clause is not None:
            stmt = stmt.where(entity_clause)
        rows = (await session.execute(stmt)).all()
        for chunk, item in rows:
            by_id.setdefault(str(chunk.id), _to_chunk(chunk, item, 0.0))

    # Keyword leg: ILIKE content for quoted strings / numbers / proper nouns.
    keywords = _keywords(question)
    if keywords:
        clause = or_(*[Chunk.chunk_text.ilike(f"%{kw}%") for kw in keywords])
        stmt = _deal_join(deal_uuid).where(clause)
        if entity_clause is not None:
            stmt = stmt.where(entity_clause)
        rows = (await session.execute(stmt.limit(20))).all()
        for chunk, item in rows:
            by_id.setdefault(str(chunk.id), _to_chunk(chunk, item, 0.0))

    results = list(by_id.values())
    results.sort(key=lambda r: r.score, reverse=True)
    return results
