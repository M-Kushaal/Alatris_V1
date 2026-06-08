"""Re-embed all chunks into the vector store at the configured EMBEDDING_DIM.

Run after switching to a real embedding model (mock dim 8 -> real dim 1536) or to
backfill the vector store from PostgreSQL (the source of truth). Vectors are a
rebuildable derived index.

Safety properties:
- Idempotent: each point stores a sha256 of its chunk text. A re-run fetches the
  existing sha per chunk and embeds ONLY chunks whose text changed or are missing,
  so re-running never re-pays to embed unchanged text.
- Dimension-aware: the collection is reused when it already exists at the current
  EMBEDDING_DIM, and recreated only when the dim differs (so the skip can work).
- Resumable: an interrupted run leaves embedded chunks in place; re-running skips
  them and finishes the rest.
- Verified: ends by asserting the stored point count equals the chunk row count.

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


def _ensure_collection(settings: Settings) -> None:
    """Reuse the chunk collection if it already exists at the current dim.

    Recreate it only when the live vector size differs (so the idempotent skip is
    possible across same-dim re-runs).
    """
    if settings.vector_backend != "qdrant":
        return
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qm

    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)
    dim = settings.embedding_dim
    if client.collection_exists(settings.qdrant_collection):
        info = client.get_collection(settings.qdrant_collection)
        params = info.config.params.vectors
        live = next(iter(params.values())).size if isinstance(params, dict) else params.size
        if live == dim:
            print(f"Collection {settings.qdrant_collection!r} exists at dim {dim}; reusing.")
            return
        print(f"Collection dim {live} != EMBEDDING_DIM {dim}; recreating.")
        client.delete_collection(settings.qdrant_collection)
    client.create_collection(
        collection_name=settings.qdrant_collection,
        vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE),
    )
    print(f"Created collection {settings.qdrant_collection!r} at dim {dim}.")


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


async def reembed(engine: Any | None = None) -> dict[str, int]:
    settings = get_settings()
    gateway = get_gateway()
    _ensure_collection(settings)
    store = get_vector_store()

    # Tests pass their own engine (a shared in-memory SQLite); only dispose an
    # engine we created ourselves.
    own_engine = engine is None
    engine = engine or create_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    embedded = 0
    skipped = 0
    expected = 0  # chunks that should have a point (i.e. whose item exists)
    async with factory() as session:
        chunks = (
            (await session.execute(select(Chunk).order_by(Chunk.item_id, Chunk.chunk_index)))
            .scalars()
            .all()
        )
        items: dict[uuid.UUID, Item | None] = {}
        for start in range(0, len(chunks), _BATCH):
            batch = list(chunks[start : start + _BATCH])
            # Skip chunks whose stored sha already matches the current text.
            existing = store.existing_shas([str(c.id) for c in batch])
            to_embed: list[Chunk] = []
            shas: dict[uuid.UUID, str] = {}
            for chunk in batch:
                sha = _sha(chunk.chunk_text)
                shas[chunk.id] = sha
                if existing.get(str(chunk.id)) == sha:
                    skipped += 1
                else:
                    to_embed.append(chunk)

            vectors = gateway.embed([c.chunk_text for c in to_embed]) if to_embed else []
            points: list[VectorPoint] = []
            for chunk, vector in zip(to_embed, vectors, strict=True):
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
                    "text_sha256": shas[chunk.id],
                }
                points.append(VectorPoint(id=str(chunk.id), vector=vector, payload=payload))
            embedded += store.upsert(points)
            done = min(start + _BATCH, len(chunks))
            print(
                f"  processed {done}/{len(chunks)} chunks (embedded {embedded}, skipped {skipped})"
            )

        # Expected point count: every chunk whose item still exists.
        for chunk in chunks:
            if chunk.item_id not in items:
                items[chunk.item_id] = await session.get(Item, chunk.item_id)
            if items[chunk.item_id] is not None:
                expected += 1

    if own_engine:
        await engine.dispose()

    total = store.count()
    print(
        f"Re-embed complete: {embedded} embedded, {skipped} skipped; "
        f"store holds {total} points; {expected} expected."
    )
    if total != expected:
        raise SystemExit(
            f"Count check FAILED: store has {total} points but expected {expected} "
            f"(one per chunk row whose item exists). The collection may hold stale "
            f"points from deleted chunks — recreate it (change dim or drop) and re-run."
        )
    print("Count check passed.")
    return {"embedded": embedded, "skipped": skipped, "total": total}


if __name__ == "__main__":
    asyncio.run(reembed())
