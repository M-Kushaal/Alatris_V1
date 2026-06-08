"""Phase 4 tests: token crypto, MIME parsing, webhook security, scoping routing,
dedup, and the no-content-before-accept compliance assertion."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.core.crypto import decrypt_token, encrypt_token
from alatris.models.audit_log import AuditLog
from alatris.models.connection import Connection
from alatris.models.item import Item
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription
from alatris.scoping.engine import create_suggestion, route_message, upsert_participants


def _eml(
    *,
    message_id: str,
    sender: str,
    to: str,
    subject: str,
    dkim: bool = True,
    spf: bool = True,
    references: str | None = None,
    body: str = "Hello, attaching context.",
) -> bytes:
    auth = []
    if dkim:
        auth.append("dkim=pass")
    if spf:
        auth.append("spf=pass")
    lines = [
        f"Message-ID: {message_id}",
        f"Return-Path: <{sender}>",
        f"From: {sender}",
        f"To: {to}",
        f"Subject: {subject}",
        f"Authentication-Results: mx.alatris.ai; {' '.join(auth)}",
        "Date: Mon, 02 Mar 2026 09:30:00 +0000",
    ]
    if references:
        lines.append(f"References: {references}")
    lines += ["", body, ""]
    return "\r\n".join(lines).encode("utf-8")


# --- unit -------------------------------------------------------------------


def test_token_crypto_round_trip_and_not_plaintext() -> None:
    blob = encrypt_token("ya29.super-secret-refresh-token")
    assert b"super-secret" not in blob  # never plaintext at rest
    assert blob.startswith(b"f1:")  # version prefix
    assert decrypt_token(blob) == "ya29.super-secret-refresh-token"


def test_mime_parser_bcc_vs_forward() -> None:
    bcc = parse_mail(
        _eml(
            message_id="<m1@apex>",
            sender="banker@advisory.com",
            to="project-falcon@deals.alatris.ai",
            subject="Project Falcon update",
        )
    )
    assert bcc.message_id == "<m1@apex>"
    assert bcc.dkim_pass and bcc.spf_pass
    assert bcc.envelope_sender == "banker@advisory.com"
    assert "project-falcon@deals.alatris.ai" in bcc.to_addrs
    assert bcc.is_forward is False

    fwd = parse_mail(
        _eml(
            message_id="<m2@apex>",
            sender="banker@advisory.com",
            to="project-falcon@deals.alatris.ai",
            subject="Fwd: a stray note",
        )
    )
    assert fwd.is_forward is True


# --- routing matrix ---------------------------------------------------------


async def _deal(client: AsyncClient, codename: str) -> tuple[str, str]:
    deal = (
        await client.post("/v1/deals", json={"codename": codename, "mandate_type": "sell_side"})
    ).json()
    return deal["id"], deal["ingest_address"]


async def test_routing_matrix(client: AsyncClient, session_factory: async_sessionmaker) -> None:
    deal_id, _ = await _deal(client, "Falcon")
    parsed = uuid.UUID(deal_id)

    async with session_factory() as session:
        # auto_ingest participant
        session.add(
            DealParticipant(
                deal_id=parsed,
                email_address="auto@buyer.com",
                source="manual",
                policy="auto_ingest",
            )
        )
        # suggest participant
        session.add(
            DealParticipant(
                deal_id=parsed,
                email_address="suggest@buyer.com",
                source="manual",
                policy="suggest",
            )
        )
        await session.commit()

    async def route(sender: str, subject: str) -> tuple[str, str | None]:
        mail = parse_mail(_eml(message_id="<x>", sender=sender, to="x@y.com", subject=subject))
        async with session_factory() as session:
            decision = await route_message(session, mail)
        return decision.action, decision.reason

    assert await route("auto@buyer.com", "anything") == ("ingest", "participant_match")
    assert await route("suggest@buyer.com", "anything") == ("suggest", "participant_match")
    assert await route("stranger@nowhere.com", "Re: Falcon diligence") == (
        "suggest",
        "codename_match",
    )
    assert await route("stranger@nowhere.com", "unrelated lunch") == ("drop", None)


async def test_suggestion_stores_no_body(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    """HARD no-go: a suggestion must never persist message content."""
    deal_id, _ = await _deal(client, "Falcon")
    secret_body = "TOPSECRET buyout figure is 999"
    mail = parse_mail(
        _eml(
            message_id="<s1>",
            sender="stranger@nowhere.com",
            to="x@y.com",
            subject="Re: Falcon",
            body=secret_body,
        )
    )
    async with session_factory() as session:
        suggestion = await create_suggestion(session, uuid.UUID(deal_id), mail, "codename_match")
        await session.commit()
        preview_text = str(suggestion.preview)
        assert secret_body not in preview_text
        assert set(suggestion.preview.keys()) <= {"sender", "subject", "date"}
        # No item row was created for the un-accepted suggestion.
        item_count = (await session.execute(select(func.count()).select_from(Item))).scalar_one()
        assert item_count == 0


# --- webhook security + ingest + dedup --------------------------------------


async def _register_connection(session: AsyncSession, email: str) -> None:
    session.add(
        Connection(provider="msgraph", account_email=email, scopes="Mail.Read", status="active")
    )
    await session.commit()


async def test_webhook_rejects_bad_dkim(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    _deal_id, address = await _deal(client, "Falcon")
    async with session_factory() as session:
        await _register_connection(session, "banker@advisory.com")
    raw = _eml(
        message_id="<bad1>",
        sender="banker@advisory.com",
        to=address,
        subject="Project",
        dkim=False,
    )
    resp = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert resp.status_code == 403
    async with session_factory() as session:
        audits = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "ingest_rejected")))
            .scalars()
            .all()
        )
        assert any(a.detail.get("reason") == "dkim_spf_failed" for a in audits)


async def test_webhook_rejects_unregistered_sender(client: AsyncClient) -> None:
    _deal_id, address = await _deal(client, "Falcon")
    raw = _eml(message_id="<bad2>", sender="impostor@evil.com", to=address, subject="Project")
    resp = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert resp.status_code == 403


async def test_webhook_ingests_bcc_and_dedups_replay(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    deal_id, address = await _deal(client, "Falcon")
    async with session_factory() as session:
        await _register_connection(session, "banker@advisory.com")

    raw = _eml(
        message_id="<thread-1@apex>",
        sender="banker@advisory.com",
        to=address,
        subject="Project Falcon kickoff",
    )
    first = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert first.status_code == 200
    assert first.json()["status"] == "ingested"

    # Replay of the same Message-ID → no duplicate item.
    replay = await client.post(
        "/v1/webhooks/ingest-mail", content=raw, headers={"Content-Type": "message/rfc822"}
    )
    assert replay.json()["status"] == "duplicate"

    async with session_factory() as session:
        item_count = (
            await session.execute(
                select(func.count()).select_from(Item).where(Item.source == "ingest_mailbox")
            )
        ).scalar_one()
        assert item_count == 1
        subs = (
            (
                await session.execute(
                    select(ConversationSubscription).where(
                        ConversationSubscription.deal_id == uuid.UUID(deal_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(subs) == 1
        assert subs[0].subscribed_via == "bcc"


async def test_upsert_participants_idempotent(session_factory: async_sessionmaker) -> None:
    async with session_factory() as session:
        # Need a real deal entity for FK; create one.
        from alatris.models.entity import Entity

        deal = Entity(entity_type="deal", name="P", status="confirmed")
        session.add(deal)
        await session.flush()
        await upsert_participants(session, deal.id, ["a@x.com", "b@x.com", "a@x.com"])
        await upsert_participants(session, deal.id, ["a@x.com"])
        await session.commit()
        count = (
            await session.execute(
                select(func.count())
                .select_from(DealParticipant)
                .where(DealParticipant.deal_id == deal.id)
            )
        ).scalar_one()
        assert count == 2
