"""Deal service: create/list/get deals stored as ``entity_type='deal'`` rows."""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.problems import ProblemException
from alatris.models.entity import Entity
from alatris.schemas.deal import DealCreate, DealOut

_SLUG_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    """Return a lowercase, hyphen-separated slug of ``value``.

    Non-alphanumeric runs collapse to a single hyphen; leading/trailing
    hyphens are stripped. Falls back to ``"deal"`` if nothing remains.
    """
    slug = _SLUG_NON_ALNUM.sub("-", value.strip().lower()).strip("-")
    return slug or "deal"


def build_ingest_address(codename: str) -> str:
    """Build the deal ingest address ``<slug>@deals.<INGEST_DOMAIN>``."""
    settings = get_settings()
    return f"{slugify(codename)}@deals.{settings.ingest_domain}"


def entity_to_deal_out(entity: Entity) -> DealOut:
    """Map a 'deal' :class:`Entity` row to a :class:`DealOut`."""
    metadata = entity.entity_metadata or {}
    mandate_type = metadata.get("mandate_type", "sell_side")
    return DealOut(
        id=str(entity.id),
        codename=entity.name,
        mandate_type=mandate_type,
        stage=metadata.get("stage", "sourcing"),
        ingest_address=metadata.get("ingest_address", build_ingest_address(entity.name)),
        item_count=0,
        last_activity_at=None,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


async def create_deal(session: AsyncSession, payload: DealCreate) -> DealOut:
    """Create a deal entity and return its :class:`DealOut` representation."""
    ingest_address = build_ingest_address(payload.codename)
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
    await session.refresh(entity)
    return entity_to_deal_out(entity)


async def list_deals(session: AsyncSession) -> list[DealOut]:
    """Return all deal entities as :class:`DealOut`, newest first."""
    stmt = select(Entity).where(Entity.entity_type == "deal").order_by(Entity.created_at.desc())
    result = await session.execute(stmt)
    return [entity_to_deal_out(entity) for entity in result.scalars().all()]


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
    return entity_to_deal_out(entity)
