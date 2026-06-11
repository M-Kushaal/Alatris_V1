"""Regression: _ensure_link must dedup against PENDING (not-yet-flushed) links.

Two references can resolve to the same entity with the same link_type (e.g. an
entity mentioned twice in one email). Without checking pending adds, both links
are flushed together and violate the (item, entity, link_type) unique constraint.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.intelligence.resolve import _ensure_link
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink


async def test_ensure_link_dedups_pending_duplicate(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        item = Item(
            item_type="email",
            data_layer="primary",
            source="gmail",
            status="processing",
            item_metadata={},
        )
        entity = Entity(
            entity_type="person", name="Jane Doe", status="provisional", entity_metadata={}
        )
        session.add_all([item, entity])
        await session.flush()

        first = await _ensure_link(session, item.id, entity.id, "mentions", 0.9, "auto")
        # Same (item, entity, link_type) again BEFORE any flush.
        second = await _ensure_link(session, item.id, entity.id, "mentions", 0.6, "pending_review")
        assert first is True
        assert second is False

        await session.flush()  # must NOT raise IntegrityError
        count = (
            await session.execute(
                select(func.count())
                .select_from(ItemEntityLink)
                .where(ItemEntityLink.item_id == item.id)
            )
        ).scalar_one()
        assert count == 1
