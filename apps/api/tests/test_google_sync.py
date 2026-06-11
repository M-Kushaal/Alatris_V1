"""Google connector step 3 — ongoing sync (history.list) + routing (Phase 4 §2.5/§2.6).

Gmail mocked with httpx.MockTransport. The mock records which message ids had their
RAW (body) fetched, so we can assert the compliance invariant: a message that isn't
scoped in never has its body fetched or persisted.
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

from alatris.connectors.google import oauth, poll
from alatris.core.crypto import encrypt_token
from alatris.models.connection import Connection
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.sync_state import SyncState

MAILBOX = "dawar.iitb@gmail.com"
_DATE = "Mon, 02 Mar 2026 09:30:00 +0000"


def _build_eml(message_id: str, sender: str, subject: str, body: str) -> bytes:
    return "\r\n".join(
        [
            f"Message-ID: {message_id}",
            f"From: {sender}",
            f"To: {MAILBOX}",
            f"Subject: {subject}",
            f"Date: {_DATE}",
            "Content-Type: text/plain",
            "",
            body,
            "",
        ]
    ).encode("utf-8")


def _msg(
    *,
    message_id: str,
    thread_id: str,
    sender: str,
    subject: str = "Hello",
    body: str = "SECRET BODY",
) -> dict[str, object]:
    return {
        "thread_id": thread_id,
        "headers": {
            "Message-ID": message_id,
            "From": sender,
            "To": MAILBOX,
            "Subject": subject,
            "Date": _DATE,
        },
        "raw": _build_eml(message_id, sender, subject, body),
    }


class _GmailMock:
    def __init__(
        self,
        *,
        profile_history_id: str = "100",
        history_refs: list[tuple[str, str]] | None = None,
        history_expired: bool = False,
        recent_refs: list[tuple[str, str]] | None = None,
        messages: dict[str, dict[str, object]] | None = None,
    ) -> None:
        self.profile_history_id = profile_history_id
        self.history_refs = history_refs or []
        self.history_expired = history_expired
        self.recent_refs = recent_refs or []
        self.messages = messages or {}
        self.raw_fetched: set[str] = set()
        self.metadata_fetched: set[str] = set()

    def _handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        if path.endswith("/profile"):
            return httpx.Response(
                200, json={"emailAddress": MAILBOX, "historyId": self.profile_history_id}
            )
        if path.endswith("/history"):
            if self.history_expired:
                return httpx.Response(404, json={"error": {"code": 404, "message": "expired"}})
            history = [
                {"messagesAdded": [{"message": {"id": mid, "threadId": tid}}]}
                for mid, tid in self.history_refs
            ]
            return httpx.Response(
                200, json={"history": history, "historyId": self.profile_history_id}
            )
        match = re.search(r"/messages/([^/?]+)$", path)
        if match:
            mid = match.group(1)
            msg = self.messages.get(mid)
            if msg is None:
                return httpx.Response(404, json={"error": "no such message"})
            if params.get("format") == "raw":
                self.raw_fetched.add(mid)
                encoded = base64.urlsafe_b64encode(msg["raw"]).decode()  # type: ignore[arg-type]
                return httpx.Response(
                    200, json={"id": mid, "threadId": msg["thread_id"], "raw": encoded}
                )
            self.metadata_fetched.add(mid)
            headers = [{"name": k, "value": v} for k, v in msg["headers"].items()]  # type: ignore[union-attr]
            return httpx.Response(
                200, json={"id": mid, "threadId": msg["thread_id"], "payload": {"headers": headers}}
            )
        if path.endswith("/messages"):  # messages.list (bounded resync)
            return httpx.Response(
                200,
                json={"messages": [{"id": mid, "threadId": tid} for mid, tid in self.recent_refs]},
            )
        return httpx.Response(404, json={"error": f"unexpected {path}"})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handler))


def _connection() -> Connection:
    blob = {
        "access_token": "AT",
        "refresh_token": "RT",
        "expiry": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "scope": " ".join(oauth.SCOPES),
    }
    conn = Connection(provider="google", account_email=MAILBOX, status="active")
    conn.encrypted_tokens = encrypt_token(json.dumps(blob))
    conn.scopes = " ".join(oauth.SCOPES)
    return conn


async def _deal(session: AsyncSession, name: str = "Project Falcon") -> uuid.UUID:
    deal = Entity(entity_type="deal", name=name, status="confirmed", entity_metadata={})
    session.add(deal)
    await session.flush()
    return deal.id


async def _seed_cursor(session: AsyncSession, cursor: str) -> None:
    session.add(
        SyncState(
            provider="gmail",
            mailbox=MAILBOX,
            resource="mail",
            cursor=cursor,
            last_synced_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await session.flush()


async def _count(session: AsyncSession, model: type, **filters: object) -> int:
    stmt = select(func.count()).select_from(model)
    for key, value in filters.items():
        stmt = stmt.where(getattr(model, key) == value)
    return int((await session.execute(stmt)).scalar_one())


# ---------------------------------------------------------------------------


async def test_first_poll_sets_baseline(session_factory: async_sessionmaker[AsyncSession]) -> None:
    mock = _GmailMock(profile_history_id="555")
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.baseline is True
        assert result.new_cursor == "555"
        state = (await session.execute(select(SyncState))).scalar_one()
        assert state.cursor == "555" and state.mailbox == MAILBOX


async def test_subscribed_thread_message_ingested(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mA", "T-sub")],
        messages={"mA": _msg(message_id="<a@x>", thread_id="T-sub", sender="someone@x.com")},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            ConversationSubscription(
                deal_id=deal_id,
                provider="gmail",
                mailbox=MAILBOX,
                conversation_ref="T-sub",
                subscribed_via="manual",
            )
        )
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.ingested == 1
        assert await _count(session, Item, source="gmail") == 1
        # cursor advanced + body fetched (scoped)
        state = (await session.execute(select(SyncState))).scalar_one()
        assert state.cursor == "200"
        assert "mA" in mock.raw_fetched


async def test_participant_auto_ingest_subscribes_thread(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mB", "T-new")],
        messages={"mB": _msg(message_id="<b@x>", thread_id="T-new", sender="vip@x.com")},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            DealParticipant(
                deal_id=deal_id, email_address="vip@x.com", source="manual", policy="auto_ingest"
            )
        )
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.ingested == 1
        assert await _count(session, Item, source="gmail") == 1
        # a subscription for the new thread was created so replies auto-ingest
        assert await _count(session, ConversationSubscription, conversation_ref="T-new") == 1


async def test_owner_address_not_registered_as_participant(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # A subscribed-thread message TO the mailbox owner must register the counterparty
    # but NOT the owner's own address (it's on every message → not a routing signal).
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mO", "T-sub")],
        messages={"mO": _msg(message_id="<o@x>", thread_id="T-sub", sender="counterparty@x.com")},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            ConversationSubscription(
                deal_id=deal_id,
                provider="gmail",
                mailbox=MAILBOX,
                conversation_ref="T-sub",
                subscribed_via="manual",
            )
        )
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            await poll.poll_connection(session, conn, http_client=client)
        registered = {
            p.email_address
            for p in (await session.execute(select(DealParticipant))).scalars().all()
        }
        assert "counterparty@x.com" in registered
        assert MAILBOX not in registered  # owner excluded


async def test_participant_suggest_is_metadata_only(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mC", "T-c")],
        messages={"mC": _msg(message_id="<c@x>", thread_id="T-c", sender="watch@x.com")},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            DealParticipant(
                deal_id=deal_id, email_address="watch@x.com", source="manual", policy="suggest"
            )
        )
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.suggested == 1
        assert await _count(session, Item, source="gmail") == 0  # no item
        suggestion = (await session.execute(select(ScopeSuggestion))).scalar_one()
        assert suggestion.provider == "gmail"
        assert set(suggestion.preview.keys()) == {"sender", "subject", "date"}  # no body
        # COMPLIANCE: the body (raw) was never fetched for a non-scoped message
        assert "mC" not in mock.raw_fetched
        assert "mC" in mock.metadata_fetched


async def test_stranger_is_dropped_nothing_stored(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mD", "T-d")],
        messages={
            "mD": _msg(
                message_id="<d@x>", thread_id="T-d", sender="stranger@x.com", subject="random"
            )
        },
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await _deal(session)  # exists but no participant/codename match
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.dropped == 1
        assert await _count(session, Item, source="gmail") == 0
        assert await _count(session, ScopeSuggestion) == 0
        # COMPLIANCE: stranger's body never fetched
        assert "mD" not in mock.raw_fetched


async def test_codename_in_subject_suggests(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("mE", "T-e")],
        messages={
            "mE": _msg(
                message_id="<e@x>",
                thread_id="T-e",
                sender="x@x.com",
                subject="Re: Falcon next steps",
            )
        },
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await _deal(session, name="Falcon")
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.suggested == 1
        assert "mE" not in mock.raw_fetched  # codename match reads subject only


async def test_vanished_message_is_skipped_not_fatal(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # history references a message id that 404s on fetch (e.g. a sent draft id that
    # was superseded) — the poll must skip it and keep going, not crash.
    mock = _GmailMock(
        profile_history_id="200",
        history_refs=[("ghost", "T-ghost")],
        messages={},  # "ghost" is not fetchable -> 404
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await _deal(session)
        await _seed_cursor(session, "100")
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.skipped == 1
        assert result.ingested == 0 and result.suggested == 0 and result.dropped == 0
        # cursor still advances so we don't re-fetch the ghost forever
        state = (await session.execute(select(SyncState))).scalar_one()
        assert state.cursor == "200"


async def test_history_expiry_triggers_bounded_resync(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _GmailMock(
        profile_history_id="900",
        history_expired=True,
        recent_refs=[("mF", "T-sub")],
        messages={"mF": _msg(message_id="<f@x>", thread_id="T-sub", sender="someone@x.com")},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            ConversationSubscription(
                deal_id=deal_id,
                provider="gmail",
                mailbox=MAILBOX,
                conversation_ref="T-sub",
                subscribed_via="manual",
            )
        )
        await _seed_cursor(session, "1")  # stale → 404 → resync
        await session.flush()
        async with mock.client() as client:
            result = await poll.poll_connection(session, conn, http_client=client)
        assert result.resynced is True
        assert result.ingested == 1
        state = (await session.execute(select(SyncState))).scalar_one()
        assert state.cursor == "900"
