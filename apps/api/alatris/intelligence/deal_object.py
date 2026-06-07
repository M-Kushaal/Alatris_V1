"""Deal-object updates (Phase 3 §2.5).

When a term sheet becomes ready, its buyer (a company entity linked to the item)
is upserted into ``deal.metadata.active_buyers``. Any later item linked to that
buyer refreshes ``last_contact``. Stage is never changed automatically — only
``metadata.suggested_stage`` may be recorded.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink


async def _linked_companies(session: AsyncSession, item_id: uuid.UUID) -> list[Entity]:
    stmt = (
        select(Entity)
        .join(ItemEntityLink, ItemEntityLink.entity_id == Entity.id)
        .where(ItemEntityLink.item_id == item_id, Entity.entity_type == "company")
    )
    return list((await session.execute(stmt)).scalars().all())


async def update_deal_object(
    session: AsyncSession,
    deal_ids: list[uuid.UUID],
    item: Item,
) -> None:
    """Upsert buyers / refresh last_contact on the deal entity from an item."""
    companies = await _linked_companies(session, item.id)
    if not companies:
        return

    is_term_sheet = item.sub_type == "term_sheet"
    last_contact = item.item_ts.isoformat() if item.item_ts else None

    for deal_id in deal_ids:
        deal = await session.get(Entity, deal_id)
        if deal is None or deal.entity_type != "deal":
            continue
        metadata: dict[str, Any] = dict(deal.entity_metadata or {})
        buyers: list[dict[str, Any]] = list(metadata.get("active_buyers", []))
        by_id = {b["entity_id"]: b for b in buyers}

        for company in companies:
            entry = by_id.get(str(company.id))
            if entry is None:
                entry = {
                    "entity_id": str(company.id),
                    "name": company.name,
                    "status": "term_sheet_received" if is_term_sheet else "in_contact",
                    "last_contact": last_contact,
                }
                buyers.append(entry)
                by_id[str(company.id)] = entry
            else:
                if is_term_sheet:
                    entry["status"] = "term_sheet_received"
                if last_contact:
                    entry["last_contact"] = last_contact

        metadata["active_buyers"] = buyers
        deal.entity_metadata = metadata
        await session.flush()
