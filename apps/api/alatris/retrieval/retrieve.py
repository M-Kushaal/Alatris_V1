"""Hybrid retrieval: vector search (Qdrant) joined with PostgreSQL structured data.

The vector store returns chunk ids + scores scoped to the deal; PostgreSQL supplies
the chunk text, section path, and the parent item's classification/metadata so the
context can carry data-layer tags and citations (Master §4.2 steps 2-4).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.vectors import VectorStore, get_vector_store
from alatris.models.chunk import Chunk
from alatris.models.item import Item
from alatris.pipeline.embed import embed_text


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


async def hybrid_retrieve(
    session: AsyncSession,
    deal_id: str,
    question: str,
    *,
    limit: int = 20,
    item_type: str | None = None,
    sub_type: str | None = None,
    data_layer: str | None = None,
    vectors: VectorStore | None = None,
) -> list[RetrievedChunk]:
    """Embed the question, vector-search within the deal, and hydrate from Postgres."""
    store = vectors or get_vector_store()
    query_vector = embed_text(question)
    hits = store.search(
        query_vector,
        deal_id=deal_id,
        limit=limit,
        item_type=item_type,
        sub_type=sub_type,
        data_layer=data_layer,
    )
    if not hits:
        return []

    score_by_id = {hit.id: hit.score for hit in hits}
    chunk_uuids = [uuid.UUID(hit.id) for hit in hits]

    stmt = select(Chunk, Item).join(Item, Item.id == Chunk.item_id).where(Chunk.id.in_(chunk_uuids))
    rows = (await session.execute(stmt)).all()

    results: list[RetrievedChunk] = []
    for chunk, item in rows:
        metadata = item.item_metadata or {}
        results.append(
            RetrievedChunk(
                chunk_id=str(chunk.id),
                item_id=str(item.id),
                text=chunk.chunk_text,
                section_path=chunk.section_path,
                item_type=item.item_type,
                sub_type=item.sub_type,
                data_layer=item.data_layer,
                file_name=metadata.get("file_name"),
                item_ts=item.item_ts,
                score=score_by_id.get(str(chunk.id), 0.0),
            )
        )
    results.sort(key=lambda result: result.score, reverse=True)
    return results
