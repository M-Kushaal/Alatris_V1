"""Microsoft Graph connector tests (Phase 4 §2.4).

Graph is mocked with httpx.MockTransport — CI needs no real Microsoft traffic.
Covers OAuth/state, encrypted-token refresh, the mail client (conversation thread
fetch via $value, delta sync), the scoping routing (metadata-only, no body before
accept), and OneDrive files + Teams transcripts. Asserts everything flows through
the EXISTING pipeline + shared scoping machinery.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.connectors.msgraph import drive_sync, mail, oauth, poll, state, sync, tokens
from alatris.core.crypto import decrypt_token, encrypt_token
from alatris.models.audit_log import AuditLog
from alatris.models.connection import Connection
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.sync_state import SyncState

CONV = "AAQkConversation1"
# Graph @odata.deltaLink / nextLink are ABSOLUTE URLs; the connector GETs them
# verbatim, so the mocks hand back absolute URLs distinguished by a ``dt`` marker.
_MAIL_DELTA = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta"
_DRIVE_DELTA = "https://graph.microsoft.com/v1.0/me/drive/root/delta"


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


def _mail_transport(conversation_id: str, raws: list[bytes]) -> httpx.MockTransport:
    by_id = {f"m{i}": raw for i, raw in enumerate(raws)}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        value = re.search(r"/messages/([^/?]+)/\$value", url)
        if value:  # raw MIME ($value) — returns bytes, not JSON
            mid = value.group(1)
            if mid in by_id:
                return httpx.Response(200, content=by_id[mid])
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if "internetMessageId" in url:  # resolve Message-ID -> conversationId
            return httpx.Response(
                200, json={"value": [{"id": "m0", "conversationId": conversation_id}]}
            )
        if "conversationId" in url:  # list messages in a conversation
            return httpx.Response(200, json={"value": [{"id": mid} for mid in by_id]})
        return httpx.Response(404, json={"error": {"code": "unexpected"}})

    return httpx.MockTransport(handler)


def _client(transport: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport)


def _msgraph_connection(email: str = "deal.lead@contoso.com") -> Connection:
    blob = {
        "access_token": "AT",
        "refresh_token": "RT",
        "expiry": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),  # valid → no refresh
        "scope": " ".join(oauth.SCOPES),
    }
    conn = Connection(provider="msgraph", account_email=email, status="active")
    conn.encrypted_tokens = encrypt_token(json.dumps(blob))
    conn.scopes = " ".join(oauth.SCOPES)
    return conn


async def _deal_and_connection(session: AsyncSession) -> tuple[uuid.UUID, Connection]:
    deal = Entity(entity_type="deal", name="Project Falcon", status="confirmed", entity_metadata={})
    conn = _msgraph_connection()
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


# -- OAuth + state (unit) ----------------------------------------------------


def test_consent_url_has_readonly_scopes_and_offline() -> None:
    url = oauth.build_consent_url("STATE123")
    assert "login.microsoftonline.com" in url
    assert "offline_access" in url  # refresh token
    assert "Mail.Read" in url and "OnlineMeetingTranscript.Read.All" in url
    assert "state=STATE123" in url
    # read-only ONLY — never a write scope
    assert "Mail.ReadWrite" not in url and "Files.ReadWrite" not in url


def test_state_sign_and_verify_roundtrip() -> None:
    token = state.sign_state(secret="s")
    assert state.verify_state(token, secret="s") is True
    assert state.verify_state(token, secret="other") is False  # wrong secret
    assert state.verify_state("garbage", secret="s") is False


# -- tokens (unit) -----------------------------------------------------------


async def test_token_store_roundtrip_not_plaintext(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        resp = {"access_token": "secret-AT", "refresh_token": "secret-RT", "expires_in": 3600}
        conn = await tokens.store_msgraph_connection(
            session, "x@contoso.com", resp, scopes=oauth.SCOPES
        )
        assert b"secret-AT" not in (conn.encrypted_tokens or b"")  # encrypted at rest
        bundle = tokens.load_tokens(conn)
        assert bundle.access_token == "secret-AT"
        assert bundle.refresh_token == "secret-RT"


async def test_refresh_on_demand_when_expired(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"access_token": "fresh-AT", "expires_in": 3600, "refresh_token": "RT2"}
        )

    async with session_factory() as session:
        blob = {
            "access_token": "old",
            "refresh_token": "RT",
            "expiry": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),  # expired
            "scope": "",
        }
        conn = Connection(provider="msgraph", account_email="x@contoso.com", status="active")
        conn.encrypted_tokens = encrypt_token(json.dumps(blob))
        session.add(conn)
        await session.flush()
        async with _client(httpx.MockTransport(handler)) as client:
            token = await tokens.get_valid_access_token(
                session, conn, http_client=client, redis_client=None
            )
        assert token == "fresh-AT"


async def test_revoked_refresh_flips_status(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    async with session_factory() as session:
        blob = {
            "access_token": "old",
            "refresh_token": "RT",
            "expiry": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
            "scope": "",
        }
        conn = Connection(provider="msgraph", account_email="x@contoso.com", status="active")
        conn.encrypted_tokens = encrypt_token(json.dumps(blob))
        session.add(conn)
        await session.flush()
        async with _client(httpx.MockTransport(handler)) as client:
            with pytest.raises(tokens.ConnectionRevoked):
                await tokens.get_valid_access_token(
                    session, conn, http_client=client, redis_client=None
                )
        assert conn.status == "revoked"


# -- mail client (unit) ------------------------------------------------------


async def test_resolve_conversation_id() -> None:
    async with _client(_mail_transport(CONV, [])) as client:
        cid = await mail.resolve_conversation_id("AT", "<m1@firm.com>", client=client)
    assert cid == CONV


async def test_get_thread_raw_messages_via_value() -> None:
    raws = [_eml("<m1@firm.com>", "One"), _eml("<m2@firm.com>", "Two")]
    async with _client(_mail_transport(CONV, raws)) as client:
        out = await mail.get_thread_raw_messages("AT", CONV, client=client)
    assert out == raws


def test_metadata_to_headers_bytes() -> None:
    message = {
        "internetMessageId": "<m9@firm.com>",
        "subject": "Project Falcon update",
        "from": {"emailAddress": {"address": "banker@firm.com"}},
        "toRecipients": [{"emailAddress": {"address": "lead@contoso.com"}}],
        "ccRecipients": [{"emailAddress": {"address": "cc@buyer.com"}}],
        "sentDateTime": "2026-03-02T09:30:00Z",
    }
    headers = mail.metadata_to_headers_bytes(message).decode()
    assert "Message-ID: <m9@firm.com>" in headers
    assert "From: banker@firm.com" in headers
    assert "Cc: cc@buyer.com" in headers
    assert headers.endswith("\r\n\r\n")  # headers only, empty body


async def test_delta_baseline_and_list() -> None:
    now_link = f"{_MAIL_DELTA}?dt=now"
    next_link = f"{_MAIL_DELTA}?dt=next"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "deltatoken=latest" in url:
            return httpx.Response(200, json={"value": [], "@odata.deltaLink": now_link})
        if "dt=now" in url:
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"id": "mA", "conversationId": "C1"},
                        {"id": "mB", "conversationId": "C1", "@removed": {"reason": "deleted"}},
                    ],
                    "@odata.deltaLink": next_link,
                },
            )
        return httpx.Response(404, json={"error": {"code": "unexpected"}})

    async with _client(httpx.MockTransport(handler)) as client:
        baseline = await mail.delta_baseline("AT", client=client)
        assert baseline == now_link
        refs, new_dl = await mail.list_delta("AT", now_link, client=client)
    assert refs == [("mA", "C1")]  # @removed skipped
    assert new_dl == next_link


async def test_list_delta_expired_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(410, json={"error": {"code": "syncStateNotFound"}})

    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(mail.DeltaExpired):
            await mail.list_delta("AT", f"{_MAIL_DELTA}?dt=old", client=client)


# -- fetch + ingest (integration) --------------------------------------------


async def test_fetch_and_ingest_thread(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<m1@firm.com>", "Kickoff"), _eml("<m2@firm.com>", "Re: Kickoff")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(_mail_transport(CONV, raws)) as client:
            result = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, CONV, http_client=client
            )
        assert result.ingested == 2 and result.skipped == 0
        assert len(await _items_for_deal(session, deal_id)) == 2

        subscription = (
            await session.execute(
                select(ConversationSubscription).where(
                    ConversationSubscription.conversation_ref == CONV
                )
            )
        ).scalar_one()
        assert subscription.provider == "msgraph"
        assert subscription.deal_id == deal_id

        participants = (
            await session.execute(
                select(func.count())
                .select_from(DealParticipant)
                .where(DealParticipant.deal_id == deal_id)
            )
        ).scalar_one()
        assert participants >= 1


async def test_refetch_dedups_by_message_id(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<m1@firm.com>", "Kickoff"), _eml("<m2@firm.com>", "Re: Kickoff")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(_mail_transport(CONV, raws)) as client:
            first = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, CONV, http_client=client
            )
            second = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, CONV, http_client=client
            )
        assert first.ingested == 2
        assert second.ingested == 0 and second.skipped == 2  # canonical already present
        assert len(await _items_for_deal(session, deal_id)) == 2


async def test_attachment_becomes_child_item(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(_mail_transport(CONV, [_EML_WITH_ATTACHMENT])) as client:
            result = await sync.fetch_and_ingest_thread(
                session, conn, deal_id, CONV, http_client=client
            )
        assert result.ingested == 1
        items = await _items_for_deal(session, deal_id)
        assert len(items) == 2  # parent email + attachment child
        children = [i for i in items if (i.item_metadata or {}).get("parent_item_id")]
        assert len(children) == 1
        assert children[0].item_metadata.get("file_name") == "note.txt"


async def test_resolve_and_fetch_thread(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raws = [_eml("<solo@firm.com>", "Solo thread")]
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        async with _client(_mail_transport(CONV, raws)) as client:
            result = await sync.resolve_and_fetch_thread(
                session, conn, deal_id, "<solo@firm.com>", http_client=client
            )
        assert result is not None
        assert result.conversation_id == CONV and result.ingested == 1


# -- ongoing poll + scoping (integration) ------------------------------------


def _poll_transport(
    refs: list[tuple[str, str]],
    raws_by_id: dict[str, bytes],
    *,
    value_fetches: set[str] | None = None,
) -> httpx.MockTransport:
    """Delta returns ``refs``; metadata/$value served per message id from ``raws_by_id``.

    If ``value_fetches`` is given, every message id whose raw body ($value) is GET'd is
    recorded into it — lets a test prove a non-scoped message's body is never *fetched*
    (not merely never stored).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "deltatoken=latest" in url:
            return httpx.Response(
                200, json={"value": [], "@odata.deltaLink": f"{_MAIL_DELTA}?dt=1"}
            )
        if "dt=1" in url:
            return httpx.Response(
                200,
                json={
                    "value": [{"id": mid, "conversationId": cid} for mid, cid in refs],
                    "@odata.deltaLink": f"{_MAIL_DELTA}?dt=2",
                },
            )
        value = re.search(r"/messages/([^/?]+)/\$value", url)
        if value:
            if value_fetches is not None:
                value_fetches.add(value.group(1))
            raw = raws_by_id.get(value.group(1))
            return httpx.Response(200, content=raw) if raw else httpx.Response(404, json={})
        meta = re.search(r"/messages/([^/?]+)", url)
        if meta and "%24select" in url or (meta and "$select" in url):
            mid = meta.group(1)
            raw = raws_by_id.get(mid)
            if raw is None:
                return httpx.Response(404, json={})
            from alatris.connectors.ingest_mailbox.parser import parse_mail

            p = parse_mail(raw)
            return httpx.Response(
                200,
                json={
                    "internetMessageId": p.message_id,
                    "subject": p.subject,
                    "from": {"emailAddress": {"address": p.from_addr}},
                    "toRecipients": [{"emailAddress": {"address": a}} for a in p.to_addrs],
                    "ccRecipients": [],
                    "sentDateTime": "2026-03-02T09:30:00Z",
                },
            )
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


async def test_poll_baseline_then_subscribed_ingest(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    raw = _eml("<new1@firm.com>", "Reply on subscribed thread")
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        # Pre-subscribe the conversation to the deal.
        await sync.ensure_subscription(session, deal_id, conn.account_email, "C-sub")

        transport = _poll_transport([("mNew", "C-sub")], {"mNew": raw})
        async with _client(transport) as client:
            base = await poll.poll_connection(session, conn, http_client=client)
            assert base.baseline is True  # first poll just stores the cursor
            run = await poll.poll_connection(session, conn, http_client=client)
        assert run.ingested == 1
        assert len(await _items_for_deal(session, deal_id)) == 1


async def test_poll_routes_participant_and_drops_unknown(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    auto_raw = _eml("<auto@firm.com>", "Hello", sender="known@buyer.com")
    # Unrelated addresses on both ends so no participant matches and the subject
    # carries no deal codename → the stray must drop (nothing persisted).
    stray_raw = (
        b"Message-ID: <stray@firm.com>\r\nFrom: stranger@nowhere.com\r\n"
        b"To: nobody@elsewhere.com\r\nSubject: Unrelated lunch\r\n\r\nLunch plans.\r\n"
    )
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        session.add(
            DealParticipant(
                deal_id=deal_id,
                email_address="known@buyer.com",
                source="manual",
                policy="auto_ingest",
            )
        )
        await session.flush()

        transport = _poll_transport(
            [("mAuto", "C-auto"), ("mStray", "C-stray")],
            {"mAuto": auto_raw, "mStray": stray_raw},
        )
        async with _client(transport) as client:
            await poll.poll_connection(session, conn, http_client=client)  # baseline
            run = await poll.poll_connection(session, conn, http_client=client)
        assert run.ingested == 1  # the auto_ingest participant's message
        assert run.dropped == 1  # the stranger's message — nothing persisted
        # Drop persisted no item and no suggestion.
        item_count = (await session.execute(select(func.count()).select_from(Item))).scalar_one()
        assert item_count == 1


async def test_poll_suggest_stores_no_body(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """HARD no-go: a suggested (not-yet-accepted) message never persists its body."""
    secret_body = (
        b"Message-ID: <sug@firm.com>\r\nFrom: stranger@nowhere.com\r\n"
        b"To: x@y.com\r\nSubject: Re: Project Falcon\r\n\r\nTOPSECRET buyout 999.\r\n"
    )
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        fetched: set[str] = set()
        transport = _poll_transport(
            [("mSug", "C-sug")], {"mSug": secret_body}, value_fetches=fetched
        )
        async with _client(transport) as client:
            await poll.poll_connection(session, conn, http_client=client)  # baseline
            run = await poll.poll_connection(session, conn, http_client=client)
        assert run.suggested == 1
        # HARD no-go: the body ($value) was never even FETCHED for the non-scoped message,
        # so its content was neither read nor stored — routing saw metadata only.
        assert "mSug" not in fetched
        suggestion = (await session.execute(select(ScopeSuggestion))).scalar_one()
        assert set(suggestion.preview.keys()) <= {"sender", "subject", "date"}
        assert b"TOPSECRET" not in json.dumps(suggestion.preview).encode()
        # No item row created for the un-accepted suggestion.
        assert (await session.execute(select(func.count()).select_from(Item))).scalar_one() == 0


async def test_poll_delta_expiry_resyncs_and_rebaselines(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Mail delta 410 → bounded resync of recent messages + a fresh deltaLink persisted."""
    raw = _eml("<recover@firm.com>", "Reply after resync")
    fresh = f"{_MAIL_DELTA}?dt=fresh"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "dt=old" in url:  # the stored (now-expired) deltaLink
            return httpx.Response(410, json={"error": {"code": "syncStateNotFound"}})
        if "deltatoken=latest" in url:  # re-baseline after expiry
            return httpx.Response(200, json={"value": [], "@odata.deltaLink": fresh})
        if "orderby" in url:  # list_recent_message_ids (bounded resync)
            return httpx.Response(200, json={"value": [{"id": "mR", "conversationId": "C-resync"}]})
        value = re.search(r"/messages/([^/?]+)/\$value", url)
        if value:
            if value.group(1) == "mR":
                return httpx.Response(200, content=raw)
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})

    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        # Subscribe the resync'd conversation so the recovered message ingests.
        await sync.ensure_subscription(session, deal_id, conn.account_email, "C-resync")
        # Seed an expired cursor (non-baseline) so the next poll hits list_delta → 410.
        session.add(
            SyncState(
                provider="msgraph",
                mailbox=conn.account_email,
                resource="mail",
                cursor=f"{_MAIL_DELTA}?dt=old",
                last_synced_at=datetime.now(UTC),
            )
        )
        await session.flush()

        async with _client(httpx.MockTransport(handler)) as client:
            run = await poll.poll_connection(session, conn, http_client=client)

        assert run.resynced is True
        assert run.ingested == 1  # the recovered message routed through the subscription
        # A fresh deltaLink was persisted so the next poll resumes cleanly (no wedge).
        state = (
            await session.execute(
                select(SyncState).where(
                    SyncState.provider == "msgraph",
                    SyncState.mailbox == conn.account_email,
                    SyncState.resource == "mail",
                )
            )
        ).scalar_one()
        assert state.cursor == fresh


# -- OneDrive + Teams transcripts (integration) ------------------------------


def _drive_transport(
    items: list[dict[str, object]], content_by_id: dict[str, bytes], recordings_id: str | None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "token=latest" in url:
            return httpx.Response(
                200, json={"value": [], "@odata.deltaLink": f"{_DRIVE_DELTA}?dt=1"}
            )
        if "dt=1" in url:
            return httpx.Response(
                200, json={"value": items, "@odata.deltaLink": f"{_DRIVE_DELTA}?dt=2"}
            )
        content = re.search(r"/items/([^/?]+)/content", url)
        if content:
            data = content_by_id.get(content.group(1))
            return httpx.Response(200, content=data) if data else httpx.Response(404, json={})
        if "/root:/Recordings" in url:
            if recordings_id:
                return httpx.Response(
                    200, json={"id": recordings_id, "folder": {}, "name": "Recordings"}
                )
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def _drive_file(
    file_id: str, name: str, parent_id: str, *, mime: str = "text/plain"
) -> dict[str, object]:
    return {
        "id": file_id,
        "name": name,
        "file": {"mimeType": mime},
        "lastModifiedDateTime": "2026-03-02T10:00:00Z",
        "parentReference": {"id": parent_id},
    }


async def test_drive_watched_folder_ingests(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    file_meta = _drive_file("F1", "memo.txt", "FOLDER-1")
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER-1", conn.account_email)

        transport = _drive_transport([file_meta], {"F1": b"Deal memo. Purchase price $50m."}, None)
        async with _client(transport) as client:
            await drive_sync.poll_drive(session, conn, http_client=client)  # baseline
            run = await drive_sync.poll_drive(session, conn, http_client=client)
        assert run.ingested == 1
        assert len(await _items_for_deal(session, deal_id)) == 1


async def test_teams_transcript_links_on_two_matches(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transcript = (
        b"Alice Buyer: Thanks for joining, alice@buyer.com here. We'll send a term sheet.\n"
        b"Bob Buyer: Sounds good, bob@buyer.com will review it.\n"
        b"Alice Buyer: We think the valuation is around fifty million.\n"
        b"Bob Buyer: Agreed, let's proceed.\n"
    )
    file_meta = _drive_file("T1", "Project Falcon sync.txt", "REC-1")
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        for addr in ("alice@buyer.com", "bob@buyer.com"):
            session.add(
                DealParticipant(
                    deal_id=deal_id, email_address=addr, source="thread", policy="suggest"
                )
            )
        await session.flush()

        transport = _drive_transport([file_meta], {"T1": transcript}, "REC-1")
        async with _client(transport) as client:
            await drive_sync.poll_drive(session, conn, http_client=client)  # baseline
            run = await drive_sync.poll_drive(session, conn, http_client=client)
        assert run.transcripts_linked == 1
        items = await _items_for_deal(session, deal_id)
        assert len(items) == 1 and items[0].item_type == "transcript"


async def test_drive_delta_expiry_resyncs_and_rebaselines(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """OneDrive delta 410 → re-baseline + bounded resync of watched folders (no wedge)."""
    file_meta = _drive_file("F9", "recovered.txt", "FOLDER-1")
    fresh = f"{_DRIVE_DELTA}?dt=fresh"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "dt=old" in url:  # the stored (now-expired) deltaLink
            return httpx.Response(410, json={"error": {"code": "resyncRequired"}})
        if "token=latest" in url:  # re-baseline after expiry
            return httpx.Response(200, json={"value": [], "@odata.deltaLink": fresh})
        if "/root:/Recordings" in url:
            return httpx.Response(404, json={})
        children = re.search(r"/items/([^/?]+)/children", url)
        if children:
            items = [file_meta] if children.group(1) == "FOLDER-1" else []
            return httpx.Response(200, json={"value": items})
        content = re.search(r"/items/([^/?]+)/content", url)
        if content:
            if content.group(1) == "F9":
                return httpx.Response(200, content=b"Recovered deal memo. Price $77m.")
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})

    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER-1", conn.account_email)
        # Seed an expired cursor so the next poll hits list_changes → 410.
        session.add(
            SyncState(
                provider="msgraph",
                mailbox=conn.account_email,
                resource="drive",
                cursor=f"{_DRIVE_DELTA}?dt=old",
                last_synced_at=datetime.now(UTC),
            )
        )
        await session.flush()

        async with _client(httpx.MockTransport(handler)) as client:
            run = await drive_sync.poll_drive(session, conn, http_client=client)

        assert run.resynced is True
        assert run.ingested == 1  # the gap file recovered via bounded folder resync
        assert len(await _items_for_deal(session, deal_id)) == 1
        state = (
            await session.execute(
                select(SyncState).where(
                    SyncState.provider == "msgraph",
                    SyncState.mailbox == conn.account_email,
                    SyncState.resource == "drive",
                )
            )
        ).scalar_one()
        assert state.cursor == fresh


async def test_poll_routes_participant_suggest(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A message from a policy='suggest' participant is suggested, never auto-ingested."""
    raw = _eml("<psug@firm.com>", "Quarterly numbers", sender="advisor@buyer.com")
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        session.add(
            DealParticipant(
                deal_id=deal_id,
                email_address="advisor@buyer.com",
                source="manual",
                policy="suggest",
            )
        )
        await session.flush()
        transport = _poll_transport([("mPS", "C-ps")], {"mPS": raw})
        async with _client(transport) as client:
            await poll.poll_connection(session, conn, http_client=client)  # baseline
            run = await poll.poll_connection(session, conn, http_client=client)
        assert run.suggested == 1 and run.ingested == 0
        assert (await session.execute(select(func.count()).select_from(Item))).scalar_one() == 0
        suggestion = (await session.execute(select(ScopeSuggestion))).scalar_one()
        assert suggestion.deal_id == deal_id


async def test_teams_transcript_suggests_on_single_match(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """1 attendee match → transcript ingested unlinked + a suggestion for the best deal."""
    transcript = b"Alice Buyer: alice@buyer.com here.\nStranger: random@nowhere.com joined.\n"
    file_meta = _drive_file("T2", "Sync.txt", "REC-1")
    async with session_factory() as session:
        deal_id, conn = await _deal_and_connection(session)
        session.add(
            DealParticipant(
                deal_id=deal_id, email_address="alice@buyer.com", source="thread", policy="suggest"
            )
        )
        await session.flush()
        transport = _drive_transport([file_meta], {"T2": transcript}, "REC-1")
        async with _client(transport) as client:
            await drive_sync.poll_drive(session, conn, http_client=client)  # baseline
            run = await drive_sync.poll_drive(session, conn, http_client=client)
        assert run.transcripts_suggested == 1
        assert run.transcripts_linked == 0 and run.transcripts_unlinked == 0
        # ingested unlinked → not on the deal, but a suggestion exists.
        assert len(await _items_for_deal(session, deal_id)) == 0
        assert (
            await session.execute(select(func.count()).select_from(ScopeSuggestion))
        ).scalar_one() == 1


async def test_teams_transcript_unlinked_on_no_match(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """0 attendee matches → transcript ingested unlinked, no suggestion."""
    transcript = b"Stranger One: a@nowhere.com\nStranger Two: b@nowhere.com\n"
    file_meta = _drive_file("T3", "Random.txt", "REC-1")
    async with session_factory() as session:
        _, conn = await _deal_and_connection(session)  # deal has no participants
        transport = _drive_transport([file_meta], {"T3": transcript}, "REC-1")
        async with _client(transport) as client:
            await drive_sync.poll_drive(session, conn, http_client=client)  # baseline
            run = await drive_sync.poll_drive(session, conn, http_client=client)
        assert run.transcripts_unlinked == 1
        assert run.transcripts_suggested == 0 and run.transcripts_linked == 0
        assert (
            await session.execute(select(func.count()).select_from(ScopeSuggestion))
        ).scalar_one() == 0


# -- OAuth routes (mirror test_google_oauth) ---------------------------------


async def test_microsoft_start_redirects(client: httpx.AsyncClient) -> None:
    resp = await client.get("/v1/auth/microsoft/start", follow_redirects=False)
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith(oauth.authorize_uri())
    assert "Mail.Read" in location
    signed = location.split("state=", 1)[1].split("&", 1)[0]
    assert state.verify_state(signed)


async def test_microsoft_callback_stores_encrypted(
    client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exchange(code: str, *, client: object = None) -> dict[str, object]:
        return {
            "access_token": "SECRET-ACCESS",
            "refresh_token": "SECRET-REFRESH",
            "expires_in": 3600,
            "scope": " ".join(oauth.requested_scopes()),
        }

    async def fake_email(access_token: str, *, client: object = None) -> str:
        return "lead@contoso.com"

    monkeypatch.setattr(oauth, "exchange_code", fake_exchange)
    monkeypatch.setattr(oauth, "fetch_account_email", fake_email)

    signed = state.sign_state()
    resp = await client.get(
        "/v1/auth/microsoft/callback", params={"code": "authcode", "state": signed}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "connected" and body["account_email"] == "lead@contoso.com"

    async with session_factory() as session:
        conn = (
            await session.execute(select(Connection).where(Connection.provider == "msgraph"))
        ).scalar_one()
        assert conn.status == "active"
        # tokens encrypted at rest — plaintext never appears in the stored bytes.
        assert conn.encrypted_tokens is not None
        assert b"SECRET-ACCESS" not in conn.encrypted_tokens
        assert b"SECRET-REFRESH" not in conn.encrypted_tokens
        assert json.loads(decrypt_token(conn.encrypted_tokens))["access_token"] == "SECRET-ACCESS"
        # connection creation is audited.
        audit = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "connection_created")))
            .scalars()
            .all()
        )
        assert any(a.target_id == str(conn.id) for a in audit)


async def test_microsoft_callback_rejects_tampered_state(client: httpx.AsyncClient) -> None:
    resp = await client.get(
        "/v1/auth/microsoft/callback", params={"code": "authcode", "state": "forged.state"}
    )
    assert resp.status_code == 400
