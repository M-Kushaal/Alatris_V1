"""Google connector step 2 — thread resolve + fetch + ingest (Phase 4 §2.5).

Gmail is mocked with httpx.MockTransport. Asserts the whole thread flows through
the EXISTING pipeline (items + chunks), attachments become child items, dedup by
Message-ID yields one canonical item, and the subscription + participants register.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.connectors.google import gmail, oauth, sync
from alatris.core.crypto import encrypt_token
from alatris.models.connection import Connection
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription

THREAD = "T-thread-1"


def _eml(message_id: str, subject: str, *, sender: str = "banker@firm.com") -> bytes:
    lines = [
        f"Message-ID: {message_id}",
        f"From: {sender}",
        "To: counterparty@buyer.com",
        f"Subject: {subject}",
        "Date: Mon, 02 Mar 2026 09:30:00 +0000",
        "Content-Type: text/plain",
        "",
        f"Body of {subject}. The purchase price is $100m.",
        "",
    ]
    return "\r\n".join(lines).encode("utf-8")


_EML_WITH_ATTACHMENT = (
    b"Message-ID: <att-1@firm.com>\r\nFrom: banker@firm.com\r\nTo: counterparty@buyer.com\r\n"
    b"Subject: With attachment\r\nMIME-Version: 1.0\r\n"
    b'Content-Type: multipart/mixed; boundary="BNDRY"\r\n\r\n'
    b"--BNDRY\r\nContent-Type: text/plain\r\n\r\nHello team, see the attached note.\r\n"
    b"--BNDRY\r\nContent-Type: text/plain\r\n"
    b'Content-Disposition: attachment; filename="note.txt"\r\n\r\n'
    b"Attachment body content here.\r\n--BNDRY--\r\n"
)


def _transport(thread_id: str, raws: list[bytes]) -> httpx.MockTransport:
    by_id = {f"m{i}": raw for i, raw in enumerate(raws)}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        message_get = re.search(r"/messages/([^/?]+)", url)
        if message_get:  # messages.get format=raw
            mid = message_get.group(1)
            if mid in by_id:
                encoded = base64.urlsafe_b64encode(by_id[mid]).decode()
                return httpx.Response(200, json={"id": mid, "raw": encoded})
            return httpx.Response(404, json={"error": "no such message"})
        if "/messages" in url:  # rfc822msgid search
            return httpx.Response(200, json={"messages": [{"id": "m0", "threadId": thread_id}]})
        if f"/threads/{thread_id}" in url:  # threads.get format=minimal -> message ids
            return httpx.Response(
                200, json={"id": thread_id, "messages": [{"id": mid} for mid in by_id]}
            )
        return httpx.Response(404, json={"error": "unexpected url"})

    return httpx.MockTransport(handler)


def _client(thread_id: str, raws: list[bytes]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport(thread_id, raws))


def _google_connection(email: str = "dawar.iitb@gmail.com") -> Connection:
    blob = {
        "access_token": "AT",
        "refresh_token": "RT",
        "expiry": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),  # valid → no refresh
        "scope": " ".join(oauth.SCOPES),
    }
    conn = Connection(provider="google", account_email=email, status="active")
    conn.encrypted_tokens = encrypt_token(json.dumps(blob))
    conn.scopes = " ".join(oauth.SCOPES)
    return conn


async def _deal_and_connection(session: AsyncSession) -> tuple[uuid.UUID, Connection]:
    deal = Entity(entity_type="deal", name="Project Falcon", status="confirmed", entity_metadata={})
    conn = _google_connection()
    session.add_all([deal, conn])
    await session.flush()
    return deal.id, conn


async def _items_for_deal(session: AsyncSession, deal_id: uuid.UUID) -> list[Item]:
    rows = (
        await session.execute(
            select(Item)
            .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
            .where(
                ItemEntityLink.entity_id == deal_id,
                ItemEntityLink.link_type == "belongs_to_deal",
            )
        )
    ).scalars()
    return list(rows)


# -- Gmail client (unit) -----------------------------------------------------


async def test_resolve_thread_id() -> None:
    async with _client(THREAD, []) as client:
        tid = await gmail.resolve_thread_id("AT", "<m1@firm.com>", client=client)
    assert tid == THREAD


async def test_get_thread_raw_messages_decodes() -> None:
    raws = [_eml("<m1@firm.com>", "One"), _eml("<m2@firm.com>", "Two")]
    async with _client(THREAD, raws) as client:
        out = await gmail.get_thread_raw_messages("AT", THREAD, client=client)
    assert out == raws


# -- fetch + ingest (integration) --------------------------------------------


async def test_fetch_and_ingest_thread(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<m1@firm.com>", "Kickoff"), _eml("<m2@firm.com>", "Re: Kickoff")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(THREAD, raws) as client:
            result = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, THREAD, http_client=client
            )
        assert result.ingested == 2
        assert result.skipped == 0
        assert len(await _items_for_deal(session, deal_id)) == 2

        sub = (
            await session.execute(
                select(ConversationSubscription).where(
                    ConversationSubscription.conversation_ref == THREAD
                )
            )
        ).scalar_one()
        assert sub.provider == "gmail"
        assert sub.deal_id == deal_id

        participants = (
            await session.execute(
                select(func.count())
                .select_from(DealParticipant)
                .where(DealParticipant.deal_id == deal_id)
            )
        ).scalar_one()
        assert participants >= 1  # thread participants registered on the deal


async def test_refetch_dedups_by_message_id(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<m1@firm.com>", "Kickoff"), _eml("<m2@firm.com>", "Re: Kickoff")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(THREAD, raws) as client:
            first = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, THREAD, http_client=client
            )
            second = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, THREAD, http_client=client
            )
        assert first.ingested == 2
        assert second.ingested == 0 and second.skipped == 2  # canonical already present
        assert len(await _items_for_deal(session, deal_id)) == 2  # no duplicates


async def test_attachment_becomes_child_item(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(THREAD, [_EML_WITH_ATTACHMENT]) as client:
            result = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, THREAD, http_client=client
            )
        assert result.ingested == 1
        items = await _items_for_deal(session, deal_id)
        # parent email + attachment child item
        assert len(items) == 2
        children = [i for i in items if (i.item_metadata or {}).get("parent_item_id")]
        assert len(children) == 1
        assert children[0].item_metadata.get("file_name") == "note.txt"


async def test_resolve_and_fetch_thread(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<solo@firm.com>", "Solo thread")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(THREAD, raws) as client:
            result = await sync.resolve_and_fetch_thread(
                session, conn, deal_id, "<solo@firm.com>", http_client=client
            )
        assert result is not None
        assert result.thread_id == THREAD
        assert result.ingested == 1
