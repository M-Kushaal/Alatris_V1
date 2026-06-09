"""Deal service: create/list/get deals stored as ``entity_type='deal'`` rows."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.problems import ProblemException
from alatris.models.entity import Entity
from alatris.models.ingest_address import IngestAddress
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.schemas.deal import DealCreate, DealOut

DEAL_LINK_TYPE = "belongs_to_deal"

_SLUG_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    """Return a lowercase, hyphen-separated slug of ``value``.

    Non-alphanumeric runs collapse to a single hyphen; leading/trailing
    hyphens are stripped. Falls back to ``"deal"`` if nothing remains.
    """
    slug = _SLUG_NON_ALNUM.sub("-", value.strip().lower()).strip("-")
    return slug or "deal"


def build_ingest_address(codename: str, *, suffix: str | None = None) -> str:
    """Build the deal ingest address ``<slug>[-<suffix>]@deals.<INGEST_DOMAIN>``.

    ``create_deal`` passes a short random ``suffix`` so two deals that share a
    codename get distinct addresses and never collide on the UNIQUE constraint.
    The no-suffix form is the deterministic display fallback for legacy rows.
    """
    settings = get_settings()
    slug = slugify(codename)
    local = f"{slug}-{suffix}" if suffix else slug
    return f"{local}@deals.{settings.ingest_domain}"


def entity_to_deal_out(
    entity: Entity,
    *,
    item_count: int = 0,
    last_activity_at: datetime | None = None,
) -> DealOut:
    """Map a 'deal' :class:`Entity` row to a :class:`DealOut`."""
    metadata = entity.entity_metadata or {}
    mandate_type = metadata.get("mandate_type", "sell_side")
    return DealOut(
        id=str(entity.id),
        codename=entity.name,
        mandate_type=mandate_type,
        stage=metadata.get("stage", "sourcing"),
        ingest_address=metadata.get("ingest_address", build_ingest_address(entity.name)),
        item_count=item_count,
        last_activity_at=last_activity_at,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


async def _deal_item_stats(
    session: AsyncSession, deal_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, datetime | None]]:
    """Return ``{deal_id: (item_count, last_activity_at)}`` for the given deals."""
    if not deal_ids:
        return {}
    stmt = (
        select(
            ItemEntityLink.entity_id,
            func.count(Item.id),
            func.max(Item.created_at),
        )
        .join(Item, Item.id == ItemEntityLink.item_id)
        .where(
            ItemEntityLink.link_type == DEAL_LINK_TYPE,
            ItemEntityLink.entity_id.in_(deal_ids),
        )
        .group_by(ItemEntityLink.entity_id)
    )
    result = await session.execute(stmt)
    return {row[0]: (row[1], row[2]) for row in result.all()}


async def create_deal(session: AsyncSession, payload: DealCreate) -> DealOut:
    """Create a deal entity and return its :class:`DealOut` representation."""
    # Random suffix keeps the address unique even when two deals share a codename.
    ingest_address = build_ingest_address(payload.codename, suffix=secrets.token_hex(3))
    entity = Entity(
        entity_type="deal",
        name=payload.codename,
        status="confirmed",
        entity_metadata={
            "stage": "sourcing",
            "mandate_type": payload.mandate_type,
            "ingest_address": ingest_address,
            "valuation_range": None,
            "active_buyers": [],
        },
    )
    session.add(entity)
    await session.flush()
    # Register the inbound ingest address for webhook → deal resolution (Phase 4).
    session.add(IngestAddress(deal_id=entity.id, address=ingest_address.lower()))
    await session.flush()
    await session.refresh(entity)
    return entity_to_deal_out(entity)


async def list_deals(session: AsyncSession) -> list[DealOut]:
    """Return all deal entities as :class:`DealOut`, newest first."""
    stmt = select(Entity).where(Entity.entity_type == "deal").order_by(Entity.created_at.desc())
    result = await session.execute(stmt)
    deals = list(result.scalars().all())
    stats = await _deal_item_stats(session, [deal.id for deal in deals])
    return [
        entity_to_deal_out(
            deal,
            item_count=stats.get(deal.id, (0, None))[0],
            last_activity_at=stats.get(deal.id, (0, None))[1],
        )
        for deal in deals
    ]


async def get_deal(session: AsyncSession, deal_id: str) -> DealOut:
    """Return one deal by id, or raise a 404 :class:`ProblemException`."""
    try:
        parsed_id = uuid.UUID(deal_id)
    except ValueError:
        raise ProblemException(
            status=404,
            title="Deal not found",
            detail=f"No deal exists with id {deal_id!r}.",
        ) from None

    stmt = select(Entity).where(Entity.id == parsed_id, Entity.entity_type == "deal")
    result = await session.execute(stmt)
    entity = result.scalar_one_or_none()
    if entity is None:
        raise ProblemException(
            status=404,
            title="Deal not found",
            detail=f"No deal exists with id {deal_id!r}.",
        )
    stats = await _deal_item_stats(session, [entity.id])
    item_count, last_activity_at = stats.get(entity.id, (0, None))
    return entity_to_deal_out(entity, item_count=item_count, last_activity_at=last_activity_at)
