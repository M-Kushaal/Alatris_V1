"""Workstream F: activation of built-but-dead code.

Covers: scoping route_message on the webhook path, backward_scan worker trigger,
the Celery beat schedule, coverage-gap silence detection, and the SyncState writer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.models.connection import Connection
from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.participant import DealParticipant
from alatris.models.suggestion import ScopeSuggestion
from alatris.services.sync_state import update_sync_state
from alatris.views.refresh import refresh_views


def _eml(
    *, message_id: str, sender: str, to: str, subject: str, references: str | None = None
) -> bytes:
    lines = [
        f"Message-ID: {message_id}",
        f"Return-Path: <{sender}>",
        f"From: {sender}",
        f"To: {to}",
        f"Subject: {subject}",
        "Authentication-Results: mx.alatris.ai; dkim=pass spf=pass",
        "Date: Mon, 02 Mar 2026 09:30:00 +0000",
    ]
    if references:
        lines.append(f"References: {references}")
    lines += ["", "Body text never persisted before accept.", ""]
    return "\r\n".join(lines).encode("utf-8")


async def _register_connection(session: AsyncSession, email: str) -> None:
    session.add(
        Connection(provider="msgraph", account_email=email, scopes="Mail.Read", status="active")
    )
    await session.commit()


async def _deal(client: AsyncClient, codename: str) -> str:
    deal = (
        await client.post("/v1/deals", json={"codename": codename, "mandate_type": "sell_side"})
    ).json()
    return deal["id"]


# --- F1: scoping route_message wired into the webhook ------------------------


async def test_webhook_routes_suggest_participant(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    """A message with no deal address, from a 'suggest' participant, becomes a
    suggestion (no item, no body persisted)."""
    deal_id = await _deal(client, "Falcon")
    async with session_factory() as session:
        await _register_connection(session, "buyer@firm.com")
        session.add(
            DealParticipant(
                deal_id=uuid.UUID(deal_id),
                email_address="buyer@firm.com",
                source="manual",
                policy="suggest",
            )
        )
        await session.commit()

    raw = _eml(
        message_id="<route-suggest>",
        sender="buyer@firm.com",
        to="colleague@firm.com",  # NOT a deal ingest address
        subject="Re: some private thread",
        references="<thread-x>",
    )
    resp = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "suggested"

    async with session_factory() as session:
        items = (
            await session.execute(
                select(func.count()).select_from(Item).where(Item.source == "ingest_mailbox")
            )
        ).scalar_one()
        assert items == 0  # nothing ingested
        suggestions = (
            (
                await session.execute(
                    select(ScopeSuggestion).where(ScopeSuggestion.deal_id == uuid.UUID(deal_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(suggestions) == 1
        assert suggestions[0].status == "pending"


async def test_webhook_drops_unmatched_message(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    """A registered sender with no participant match and no codename → dropped."""
    await _deal(client, "Falcon")
    async with session_factory() as session:
        await _register_connection(session, "stranger@firm.com")

    raw = _eml(
        message_id="<route-drop>",
        sender="stranger@firm.com",
        to="someone@firm.com",
        subject="completely unrelated subject",
    )
    resp = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "dropped"


# --- F2: backward_scan via the worker trigger --------------------------------


async def test_trigger_backward_scan_runs_inline(
    session_factory: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In inline mode, trigger_backward_scan delegates to run_backward_scan."""
    import alatris.workers.tasks.backward_scan as bs

    calls: list[str] = []

    async def _fake(session: AsyncSession, entity_id: str, **_: object) -> int:
        calls.append(entity_id)
        return 0

    monkeypatch.setattr(bs, "run_backward_scan", _fake)
    eid = str(uuid.uuid4())
    async with session_factory() as session:
        await bs.trigger_backward_scan(session, eid)
    assert calls == [eid]


# --- F3: Celery beat schedule registered -------------------------------------


def test_beat_schedule_registered() -> None:
    from alatris.workers.celery_app import celery_app

    scheduled = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert {
        "alatris.refresh_all_views",
        "alatris.metrics_daily_rollup",
        "alatris.reconcile_neo4j",
    } <= scheduled
    # The scheduled task names are actually registered tasks.
    assert "alatris.metrics_daily_rollup" in celery_app.tasks
    assert "alatris.reconcile_neo4j" in celery_app.tasks


# --- F4: coverage-gap silence detection --------------------------------------


async def test_refresh_views_detects_silent_thread(
    session_factory: async_sessionmaker,
) -> None:
    async with session_factory() as session:
        deal = Entity(entity_type="deal", name="Atlas", status="confirmed", entity_metadata={})
        session.add(deal)
        await session.flush()

        old = Item(
            item_type="email",
            data_layer="primary",
            source="ingest_mailbox",
            status="ready",
            item_metadata={"subject": "Old Negotiation"},
            item_ts=datetime.now(UTC) - timedelta(days=30),
        )
        recent = Item(
            item_type="email",
            data_layer="primary",
            source="ingest_mailbox",
            status="ready",
            item_metadata={"subject": "Recent Chat"},
            item_ts=datetime.now(UTC) - timedelta(days=1),
        )
        session.add_all([old, recent])
        await session.flush()
        for item in (old, recent):
            session.add(
                ItemEntityLink(
                    item_id=item.id,
                    entity_id=deal.id,
                    link_type="belongs_to_deal",
                    confidence=1.0,
                    review_status="auto",
                )
            )
        await session.commit()

        counts = await refresh_views(session, deal.id)
        await session.commit()
        assert counts["gaps"] == 1  # only the 30-day-old thread is silent

        gaps = (
            (
                await session.execute(
                    select(CoverageGap).where(
                        CoverageGap.deal_id == deal.id, CoverageGap.kind == "thread_silent"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(gaps) == 1
        assert "Old Negotiation" in gaps[0].ref["subject"]


# --- F5: SyncState writer + /sync/status -------------------------------------


async def test_update_sync_state_upserts(session_factory: async_sessionmaker) -> None:
    async with session_factory() as session:
        first = await update_sync_state(session, "msgraph", "u@x.com")
        second = await update_sync_state(session, "msgraph", "u@x.com")
        assert first.id == second.id  # same row, updated in place


async def test_sync_status_not_stale_after_recent_sync(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    async with session_factory() as session:
        session.add(
            Connection(
                provider="msgraph",
                account_email="user@firm.com",
                scopes="Mail.Read",
                status="active",
            )
        )
        await session.flush()
        await update_sync_state(session, "msgraph", "user@firm.com")
        await session.commit()

    resp = await client.get("/v1/sync/status")
    assert resp.status_code == 200
    mine = [c for c in resp.json()["connections"] if c["account_email"] == "user@firm.com"]
    assert mine and mine[0]["stale"] is False
