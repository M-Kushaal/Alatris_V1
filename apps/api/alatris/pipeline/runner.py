"""Pipeline orchestration: process one item end to end.

``run_item_pipeline`` is the single async entry point used by both the inline
ingest path (request session) and the Celery worker task (its own session). It is
idempotent on item status: an item already ``ready`` is left untouched.

Steps: load raw bytes -> extract (parser/vision) -> classify -> chunk -> embed ->
persist chunks -> upsert vectors -> structured extraction (term sheets) -> mark
``ready`` (or ``failed`` if extraction yields nothing).
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.gateway import Gateway, get_gateway
from alatris.core.storage import ObjectStore, get_object_store
from alatris.core.vectors import VectorPoint, VectorStore, get_vector_store
from alatris.models.chunk import Chunk
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.pipeline.chunk import chunk_item
from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.embed import embed_texts
from alatris.pipeline.extract import extract_text
from alatris.pipeline.structured import extract_term_sheet_fields


async def _deal_ids_for_item(session: AsyncSession, item_id: uuid.UUID) -> list[str]:
    stmt = select(ItemEntityLink.entity_id).where(
        ItemEntityLink.item_id == item_id,
        ItemEntityLink.link_type == "belongs_to_deal",
    )
    result = await session.execute(stmt)
    return [str(row[0]) for row in result.all()]


async def run_item_pipeline(
    session: AsyncSession,
    item_id: str,
    *,
    storage: ObjectStore | None = None,
    vectors: VectorStore | None = None,
    gateway: Gateway | None = None,
) -> Item | None:
    """Process the item identified by ``item_id``. Returns the updated item.

    Does not commit; the caller owns the transaction boundary.
    """
    storage = storage or get_object_store()
    vectors = vectors or get_vector_store()
    gateway = gateway or get_gateway()

    item_pk = uuid.UUID(item_id) if isinstance(item_id, str) else item_id
    item = await session.get(Item, item_pk)
    if item is None:
        return None
    if item.status == "ready":  # Idempotent: already processed.
        return item

    metadata = dict(item.item_metadata or {})
    filename = str(metadata.get("file_name", ""))
    content_type = metadata.get("content_type")

    # 1. Detect + extract. An item with no stored bytes cannot be processed.
    if not item.file_path:
        metadata["extraction_method"] = "failed"
        item.item_metadata = metadata
        item.status = "failed"
        await session.flush()
        return item

    detection = detect(filename, content_type)
    extraction = extract_text(storage.get(item.file_path), detection, gateway=gateway)
    if extraction.method == "failed" or not extraction.text:
        metadata["extraction_method"] = "failed"
        item.item_metadata = metadata
        item.status = "failed"
        await session.flush()
        return item

    # 2. Classify (respect a prior manual reclassification).
    if metadata.get("manual_classification"):
        item_type, sub_type, data_layer = item.item_type, item.sub_type, item.data_layer
    else:
        classification = classify_item(extraction.text, filename, detection)
        item_type, sub_type, data_layer = (
            classification.item_type,
            classification.sub_type,
            classification.data_layer,
        )
        item.item_type = item_type
        item.sub_type = sub_type
        item.data_layer = data_layer

    item.content_text = extraction.text

    # 3. Re-chunk from scratch (idempotent reprocessing).
    await session.execute(
        delete(Chunk).where(Chunk.item_id == item.id).execution_options(synchronize_session=False)
    )
    vectors.delete_by_item(str(item.id))

    chunk_specs = chunk_item(item_type, sub_type, extraction.text)
    deal_ids = await _deal_ids_for_item(session, item.id)
    embeddings = embed_texts([c.text for c in chunk_specs])

    points: list[VectorPoint] = []
    for spec, vector in zip(chunk_specs, embeddings, strict=True):
        chunk = Chunk(
            item_id=item.id,
            chunk_index=spec.index,
            chunk_text=spec.text,
            token_count=spec.token_count,
            section_path=spec.section_path,
        )
        session.add(chunk)
        await session.flush()  # Assigns chunk.id for the vector point id.
        points.append(
            VectorPoint(
                id=str(chunk.id),
                vector=vector,
                payload={
                    "item_id": str(item.id),
                    "item_type": item_type,
                    "sub_type": sub_type,
                    "data_layer": data_layer,
                    "deal_ids": deal_ids,
                    "entity_ids": [],
                    "item_ts": item.item_ts.isoformat() if item.item_ts else None,
                },
            )
        )
    vectors.upsert(points)

    # 4. Structured extraction for term sheets. Deterministic field parser reads
    #    real values from the text; the gateway ``structured`` route (a quality
    #    model) is the seam that replaces this later.
    if sub_type == "term_sheet":
        metadata["extracted_fields"] = extract_term_sheet_fields(extraction.text)

    metadata["extraction_method"] = extraction.method
    metadata["chunk_count"] = len(chunk_specs)
    item.item_metadata = metadata
    item.status = "ready"
    await session.flush()
    # Reload server-managed columns so callers can read them without lazy IO.
    await session.refresh(item)
    return item
