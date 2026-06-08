"""Turn an inbound/synced message into a deal item, with Message-ID dedup.

A message can arrive twice — once as the provisional BCC copy
(``source='ingest_mailbox'``) and once as the canonical provider copy
(``source='msgraph'``/``'gmail'``). They share a Message-ID; the canonical wins
and the provisional is removed so exactly one item survives.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.storage import get_object_store
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink

DEAL_LINK_TYPE = "belongs_to_deal"


async def find_item_by_message_id(session: AsyncSession, message_id: str) -> Item | None:
    row = (
        await session.execute(select(Item).where(Item.source_ref == message_id))
    ).scalar_one_or_none()
    return row


async def dedup_canonical(session: AsyncSession, message_id: str, keep_item_id: uuid.UUID) -> int:
    """Delete any other items sharing this Message-ID (provisional copies)."""
    result = await session.execute(
        delete(Item).where(Item.source_ref == message_id, Item.id != keep_item_id)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def ingest_mail_item(
    session: AsyncSession,
    deal_id: uuid.UUID,
    *,
    raw: bytes,
    message_id: str,
    filename: str,
    source: str,
) -> Item:
    """Store raw MIME, create the item, link it to the deal, run the pipeline."""
    item = Item(
        item_type="email",
        sub_type=None,
        data_layer="primary",
        source=source,
        source_ref=message_id,
        status="processing",
        item_metadata={"file_name": filename, "content_type": "message/rfc822"},
    )
    session.add(item)
    await session.flush()

    key = f"deals/{deal_id}/ingest/{item.id}.eml"
    get_object_store().put(key, raw, content_type="message/rfc822")
    item.file_path = key
    session.add(
        ItemEntityLink(
            item_id=item.id,
            entity_id=deal_id,
            link_type=DEAL_LINK_TYPE,
            confidence=1.0,
            review_status="auto",
        )
    )
    await session.flush()

    from alatris.pipeline.runner import run_item_pipeline

    await run_item_pipeline(session, str(item.id))
    return item
