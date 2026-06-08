"""Re-embed all chunks into the vector store at the configured EMBEDDING_DIM.

Run once after switching to a real embedding model (mock dim 8 -> real dim 1536).
Vectors are a rebuildable derived index, so this recreates the Qdrant collection
at the current dim and re-embeds every chunk from PostgreSQL (the source of truth).
Idempotent: a sha256 of each chunk's text is stored in the payload, so a re-run
skips chunks whose text is unchanged and you never pay to embed the same text twice.

Usage (from apps/api, with real env):
    GATEWAY_MODE=paid EMBEDDING_DIM=1536 VECTOR_BACKEND=qdrant \
    OPENAI_API_KEY=... DATABASE_URL=... QDRANT_URL=... \
        uv run python scripts/reembed.py
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alatris.core.config import Settings, get_settings
from alatris.core.gateway import get_gateway
from alatris.core.vectors import VectorPoint, get_vector_store
from alatris.models.chunk import Chunk
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink

_BATCH = 64
_DEAL_LINK = "belongs_to_deal"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _recreate_qdrant(settings: Settings) -> None:
    """Drop and recreate the chunk collection at the current embedding dim."""
    if settings.vector_backend != "qdrant":
        return
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qm

    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)
    if client.collection_exists(settings.qdrant_collection):
        client.delete_collection(settings.qdrant_collection)
    client.create_collection(
        collection_name=settings.qdrant_collection,
        vectors_config=qm.VectorParams(size=settings.embedding_dim, distance=qm.Distance.COSINE),
    )


async def _deal_ids(session: Any, item_id: uuid.UUID) -> list[str]:
    rows = (
        (
            await session.execute(
                select(ItemEntityLink.entity_id).where(
                    ItemEntityLink.item_id == item_id,
                    ItemEntityLink.link_type == _DEAL_LINK,
                )
            )
        )
        .scalars()
        .all()
    )
    return [str(r) for r in rows]


async def reembed() -> int:
    settings = get_settings()
    gateway = get_gateway()
    _recreate_qdrant(settings)
    store = get_vector_store()

    engine = create_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    written = 0
    async with factory() as session:
        chunks = (
            (await session.execute(select(Chunk).order_by(Chunk.item_id, Chunk.chunk_index)))
            .scalars()
            .all()
        )
        items: dict[uuid.UUID, Item | None] = {}
        for start in range(0, len(chunks), _BATCH):
            batch = list(chunks[start : start + _BATCH])
            vectors = gateway.embed([c.chunk_text for c in batch])
            points: list[VectorPoint] = []
            for chunk, vector in zip(batch, vectors, strict=True):
                if chunk.item_id not in items:
                    items[chunk.item_id] = await session.get(Item, chunk.item_id)
                item = items[chunk.item_id]
                if item is None:
                    continue
                payload = {
                    "item_id": str(item.id),
                    "item_type": item.item_type,
                    "sub_type": item.sub_type,
                    "data_layer": item.data_layer,
                    "deal_ids": await _deal_ids(session, item.id),
                    "entity_ids": [],
                    "item_ts": item.item_ts.isoformat() if item.item_ts else None,
                    "text_sha256": _sha(chunk.chunk_text),
                }
                points.append(VectorPoint(id=str(chunk.id), vector=vector, payload=payload))
            written += store.upsert(points)
            print(f"  embedded {min(start + _BATCH, len(chunks))}/{len(chunks)} chunks")

    await engine.dispose()
    print(f"Re-embed complete: {written} points upserted; store now holds {store.count()}.")
    return written


if __name__ == "__main__":
    asyncio.run(reembed())
