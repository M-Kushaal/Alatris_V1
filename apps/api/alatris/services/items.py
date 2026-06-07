"""Item service: manual upload, listing, detail, reclassification.

Items are stored independently of deals and linked via an ``item_entity_links``
row of type ``belongs_to_deal`` (Master design decision: items never belong to
deals, they are linked). Raw bytes go to the object store; metadata to PostgreSQL.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.problems import ProblemException
from alatris.core.storage import ObjectStore, get_object_store
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.pipeline.detect import detect
from alatris.schemas.item import ItemOut, ItemReclassify

DEAL_LINK_TYPE = "belongs_to_deal"


@dataclass(frozen=True)
class UploadedFile:
    """A single uploaded file handed to the service by the router."""

    filename: str
    content_type: str | None
    data: bytes


def _parse_uuid(value: str, *, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ProblemException(
            status=404,
            title=f"{what} not found",
            detail=f"No {what.lower()} exists with id {value!r}.",
        ) from None


def item_to_out(item: Item, deal_id: str | None = None) -> ItemOut:
    """Map an :class:`Item` row to an :class:`ItemOut`."""
    metadata = item.item_metadata or {}
    return ItemOut(
        id=str(item.id),
        deal_id=deal_id,
        item_type=item.item_type,  # type: ignore[arg-type]
        sub_type=item.sub_type,  # type: ignore[arg-type]
        data_layer=item.data_layer,  # type: ignore[arg-type]
        source=item.source,
        source_ref=item.source_ref,
        file_name=metadata.get("file_name"),
        status=item.status,  # type: ignore[arg-type]
        chunk_count=int(metadata.get("chunk_count", 0)),
        extracted_fields=metadata.get("extracted_fields", {}),
        created_at=item.created_at,
        updated_at=item.updated_at,
        item_ts=item.item_ts,
    )


async def _require_deal(session: AsyncSession, deal_id: str) -> Entity:
    parsed = _parse_uuid(deal_id, what="Deal")
    stmt = select(Entity).where(Entity.id == parsed, Entity.entity_type == "deal")
    deal = (await session.execute(stmt)).scalar_one_or_none()
    if deal is None:
        raise ProblemException(
            status=404,
            title="Deal not found",
            detail=f"No deal exists with id {deal_id!r}.",
        )
    return deal


async def get_item_deal_id(session: AsyncSession, item_id: uuid.UUID) -> str | None:
    """Return the id of the deal an item belongs to, if any."""
    stmt = select(ItemEntityLink.entity_id).where(
        ItemEntityLink.item_id == item_id,
        ItemEntityLink.link_type == DEAL_LINK_TYPE,
    )
    result = (await session.execute(stmt)).first()
    return str(result[0]) if result else None


async def create_items(
    session: AsyncSession,
    deal_id: str,
    uploads: list[UploadedFile],
    *,
    storage: ObjectStore | None = None,
) -> list[Item]:
    """Create provisional items for a deal from uploaded files.

    Stores raw bytes, writes ``items`` rows (status ``processing``), and links each
    to the deal. Does not run the pipeline; the caller decides inline vs worker.
    """
    store = storage or get_object_store()
    deal = await _require_deal(session, deal_id)

    created: list[Item] = []
    for upload in uploads:
        detection = detect(upload.filename, upload.content_type)
        item = Item(
            item_type=detection.item_type,
            sub_type=None,
            data_layer="primary",
            source="upload",
            source_ref=None,
            status="processing",
            item_metadata={
                "file_name": upload.filename,
                "content_type": upload.content_type,
            },
        )
        session.add(item)
        await session.flush()  # assign item.id

        key = f"deals/{deal.id}/items/{item.id}/{upload.filename}"
        store.put(key, upload.data, content_type=upload.content_type)
        item.file_path = key

        session.add(
            ItemEntityLink(
                item_id=item.id,
                entity_id=deal.id,
                link_type=DEAL_LINK_TYPE,
                confidence=1.0,
                review_status="auto",
            )
        )
        created.append(item)

    await session.flush()
    # Populate server-default columns (created_at/updated_at) so callers can read
    # them without triggering implicit lazy IO on an async session.
    for item in created:
        await session.refresh(item)
    return created


async def list_items(
    session: AsyncSession,
    deal_id: str,
    *,
    item_type: str | None = None,
    sub_type: str | None = None,
    q: str | None = None,
) -> list[Item]:
    """List items linked to a deal, newest first, with optional filters."""
    await _require_deal(session, deal_id)
    parsed = uuid.UUID(deal_id)

    stmt = (
        select(Item)
        .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
        .where(
            ItemEntityLink.entity_id == parsed,
            ItemEntityLink.link_type == DEAL_LINK_TYPE,
        )
        .order_by(Item.created_at.desc())
    )
    if item_type:
        stmt = stmt.where(Item.item_type == item_type)
    if sub_type:
        stmt = stmt.where(Item.sub_type == sub_type)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Item.content_text.ilike(like), Item.source_ref.ilike(like)))

    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_item(session: AsyncSession, item_id: str) -> Item:
    """Return one item by id, or raise 404."""
    parsed = _parse_uuid(item_id, what="Item")
    item = await session.get(Item, parsed)
    if item is None:
        raise ProblemException(
            status=404,
            title="Item not found",
            detail=f"No item exists with id {item_id!r}.",
        )
    return item


async def reclassify_item(session: AsyncSession, item_id: str, payload: ItemReclassify) -> Item:
    """Apply a manual reclassification to an item and flag it as manual."""
    item = await get_item(session, item_id)
    if payload.item_type is not None:
        item.item_type = payload.item_type
    if payload.sub_type is not None:
        item.sub_type = payload.sub_type
    if payload.data_layer is not None:
        item.data_layer = payload.data_layer
    item.item_metadata = {**(item.item_metadata or {}), "manual_classification": True}
    await session.flush()
    # updated_at is recomputed server-side on update; reload to avoid lazy IO.
    await session.refresh(item)
    return item
