"""Pipeline orchestration: process one item end to end (Phase 1 §3.5).

Single async entry point for both inline ingest and the Celery worker. Stages:
detect → extract → classify → chunk → embed → vectors → structured (term sheets)
→ attachments (child items) → ready. Idempotent on status (``ready`` is a no-op
unless ``force=True``); records ``metadata.pipeline_stage`` for progress and
``metadata.failure={stage,reason}`` on error.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.gateway import Gateway, get_gateway
from alatris.core.storage import ObjectStore, get_object_store
from alatris.core.vectors import (
    VectorPoint,
    VectorStore,
    get_ref_vector_store,
    get_vector_store,
)
from alatris.intelligence.deal_object import update_deal_object
from alatris.intelligence.extract_refs import extract_references
from alatris.intelligence.graph_sync import sync_item as sync_item_graph
from alatris.intelligence.merge import detect_merges_for
from alatris.intelligence.resolve import resolve_item_references
from alatris.models.chunk import Chunk
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.pipeline.chunk import chunk_item
from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.embed import embed_texts
from alatris.pipeline.extract import Attachment, extract_text
from alatris.pipeline.structured import extract_term_sheet
from alatris.workers.tasks.backward_scan import trigger_backward_scan

DEAL_LINK_TYPE = "belongs_to_deal"


async def _deal_ids_for_item(session: AsyncSession, item_id: uuid.UUID) -> list[uuid.UUID]:
    stmt = select(ItemEntityLink.entity_id).where(
        ItemEntityLink.item_id == item_id,
        ItemEntityLink.link_type == DEAL_LINK_TYPE,
    )
    result = await session.execute(stmt)
    return [row[0] for row in result.all()]


async def _entity_ids_for_item(session: AsyncSession, item_id: uuid.UUID) -> list[uuid.UUID]:
    """Resolved (non-deal) entity links for an item — the chunk-payload entity scope."""
    stmt = select(ItemEntityLink.entity_id).where(
        ItemEntityLink.item_id == item_id,
        ItemEntityLink.link_type != DEAL_LINK_TYPE,
    )
    result = await session.execute(stmt)
    return [row[0] for row in result.all()]


async def _fail(
    session: AsyncSession, item: Item, metadata: dict[str, Any], stage: str, reason: str
) -> Item:
    metadata["pipeline_stage"] = stage
    metadata["failure"] = {"stage": stage, "reason": reason}
    item.item_metadata = metadata
    item.status = "failed"
    await session.flush()
    await session.refresh(item)
    return item


async def _spawn_attachments(
    session: AsyncSession,
    parent: Item,
    attachments: list[Attachment],
    deal_ids: list[uuid.UUID],
    storage: ObjectStore,
    vectors: VectorStore,
    gateway: Gateway,
) -> None:
    for attachment in attachments:
        child = Item(
            item_type="document",
            sub_type=None,
            data_layer="primary",
            source="upload",
            source_ref=None,
            status="processing",
            item_metadata={
                "file_name": attachment.filename,
                "content_type": attachment.content_type,
                "parent_item_id": str(parent.id),
            },
        )
        session.add(child)
        await session.flush()
        anchor = deal_ids[0] if deal_ids else parent.id
        key = f"deals/{anchor}/items/{child.id}/{attachment.filename}"
        storage.put(key, attachment.data, content_type=attachment.content_type)
        child.file_path = key
        for deal_id in deal_ids:
            session.add(
                ItemEntityLink(
                    item_id=child.id,
                    entity_id=deal_id,
                    link_type=DEAL_LINK_TYPE,
                    confidence=1.0,
                    review_status="auto",
                )
            )
        await session.flush()
        await run_item_pipeline(
            session, str(child.id), storage=storage, vectors=vectors, gateway=gateway
        )


async def run_item_pipeline(
    session: AsyncSession,
    item_id: str,
    *,
    force: bool = False,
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
    if item.status == "ready" and not force:
        return item

    metadata = dict(item.item_metadata or {})
    metadata.pop("failure", None)
    filename = str(metadata.get("file_name", ""))
    content_type = metadata.get("content_type")

    if not item.file_path:
        return await _fail(session, item, metadata, "detect", "no_stored_file")

    raw = storage.get(item.file_path)

    # 1. Detect (magic bytes).
    detection = detect(filename, content_type, raw)
    if not detection.supported:
        return await _fail(session, item, metadata, "detect", "unsupported_type")

    # 2. Extract.
    metadata["pipeline_stage"] = "extract"
    extraction = extract_text(raw, detection, gateway=gateway)
    if extraction.method == "failed" or not extraction.text:
        return await _fail(session, item, metadata, "extract", "extraction_empty")
    metadata.update(extraction.metadata)
    if extraction.item_ts is not None:
        item.item_ts = extraction.item_ts

    # 3. Classify (respect a prior manual reclassification).
    metadata["pipeline_stage"] = "classify"
    if metadata.get("manual_classification"):
        item_type, sub_type, data_layer = item.item_type, item.sub_type, item.data_layer
    else:
        classification = classify_item(extraction.text, filename, detection)
        item_type = classification.item_type
        sub_type = classification.sub_type
        data_layer = classification.data_layer
        item.item_type = item_type
        item.sub_type = sub_type
        item.data_layer = data_layer
        metadata["classification_confidence"] = classification.confidence
        metadata["classification_uncertain"] = classification.uncertain

    item.content_text = extraction.text

    # 4. Chunk; then resolve entities BEFORE building chunk payloads so each chunk
    #    carries its item's resolved entity_ids (used by entity-scoped retrieval).
    metadata["pipeline_stage"] = "chunk"
    await session.execute(
        delete(Chunk).where(Chunk.item_id == item.id).execution_options(synchronize_session=False)
    )
    vectors.delete_by_item(str(item.id))
    chunk_specs = chunk_item(item_type, sub_type, extraction.text)
    deal_ids = await _deal_ids_for_item(session, item.id)

    # Resolve references first (entities + links), then read the item's entity ids.
    metadata["pipeline_stage"] = "intelligence"
    get_ref_vector_store().delete_by_item(str(item.id))  # idempotent on reprocess
    email_meta = metadata.get("email")
    references = extract_references(
        item_type=item_type, text=extraction.text, email_meta=email_meta
    )
    resolution = await resolve_item_references(session, item.id, references, deal_ids)
    metadata["unresolved_refs"] = resolution.resolved_refs
    await session.flush()
    entity_ids = await _entity_ids_for_item(session, item.id)

    metadata["pipeline_stage"] = "embed"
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
        await session.flush()
        points.append(
            VectorPoint(
                id=str(chunk.id),
                vector=vector,
                payload={
                    "item_id": str(item.id),
                    "item_type": item_type,
                    "sub_type": sub_type,
                    "data_layer": data_layer,
                    "deal_ids": [str(d) for d in deal_ids],
                    "entity_ids": [str(e) for e in entity_ids],
                    "item_ts": item.item_ts.isoformat() if item.item_ts else None,
                },
            )
        )
    vectors.upsert(points)

    # 5. Structured extraction for term sheets (deterministic; gateway is the seam).
    if sub_type == "term_sheet":
        metadata["pipeline_stage"] = "structured"
        termsheet = extract_term_sheet(extraction.text)
        metadata["termsheet"] = termsheet
        metadata["extracted_fields"] = {k: v["value"] for k, v in termsheet.items()}
    elif not metadata.get("manual_classification"):
        # Cleared sub-type: drop any stale extraction.
        metadata.pop("termsheet", None)
        metadata.pop("extracted_fields", None)

    # 6. Downstream intelligence effects (resolution already ran in stage 4):
    #    retro-link newly created entities, detect merges, refresh the deal object,
    #    and write-behind to Neo4j (no-op when off).
    for entity_id in resolution.created_entity_ids:
        await trigger_backward_scan(session, entity_id)
        await detect_merges_for(session, uuid.UUID(entity_id))
    await update_deal_object(session, deal_ids, item)
    await sync_item_graph(session, item.id)

    metadata["extraction_method"] = extraction.method
    metadata["chunk_count"] = len(chunk_specs)
    metadata["pipeline_stage"] = "ready"
    item.item_metadata = metadata
    item.status = "ready"
    await session.flush()
    await session.refresh(item)

    # 7. Attachments → child items (once).
    if extraction.attachments and not metadata.get("attachments_spawned"):
        await _spawn_attachments(
            session, item, extraction.attachments, deal_ids, storage, vectors, gateway
        )
        metadata["attachments_spawned"] = True
        item.item_metadata = dict(metadata)
        await session.flush()
        await session.refresh(item)

    return item
