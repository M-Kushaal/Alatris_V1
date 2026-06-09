"""Onboarding summary auto-generation (Workstream G bug 4)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.models.entity import Entity
from alatris.views.onboarding import ensure_onboarding_summary


async def test_ensure_generates_when_missing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        deal = Entity(
            entity_type="deal", name="Project Atlas", status="confirmed", entity_metadata={}
        )
        session.add(deal)
        await session.commit()

        summary = await ensure_onboarding_summary(session, deal.id)
        assert summary["headline"]
        assert summary["buyers_count"] == 0
        await session.refresh(deal)
        assert deal.entity_metadata["onboarding_summary"]["headline"] == summary["headline"]


async def test_ensure_is_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        deal = Entity(
            entity_type="deal",
            name="Project Atlas",
            status="confirmed",
            entity_metadata={"onboarding_summary": {"headline": "preexisting"}},
        )
        session.add(deal)
        await session.commit()

        summary = await ensure_onboarding_summary(session, deal.id)
        assert summary["headline"] == "preexisting"  # not regenerated


async def test_trigger_refresh_populates_summary(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A view refresh (inline ingest) auto-generates the summary — no button."""
    from alatris.workers.tasks.refresh_views import trigger_refresh

    async with session_factory() as session:
        deal = Entity(
            entity_type="deal", name="Project Atlas", status="confirmed", entity_metadata={}
        )
        session.add(deal)
        await session.commit()

        await trigger_refresh(session, deal.id)
        await session.refresh(deal)
        assert "onboarding_summary" in (deal.entity_metadata or {})
