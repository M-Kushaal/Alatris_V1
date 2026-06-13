"""Google connector step 4 — Drive watched folders + Meet transcripts (Phase 4 §2.5).

Drive is mocked with httpx.MockTransport. Asserts: files in a watched deal folder
ingest through the existing pipeline (deduped, changed files replaced); Meet
transcripts auto-link when ≥2 attendees match a deal, else become a suggestion;
files in unwatched folders are ignored.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.connectors.google import drive_sync, oauth
from alatris.core.crypto import encrypt_token
from alatris.models.connection import Connection
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.participant import DealParticipant
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.sync_state import SyncState

MAILBOX = "dawar.iitb@gmail.com"


def _file(
    file_id: str, *, name: str, mime: str, parents: list[str], modified: str = "M1"
) -> dict[str, object]:
    return {
        "id": file_id,
        "name": name,
        "mimeType": mime,
        "modifiedTime": modified,
        "trashed": False,
        "parents": parents,
    }


def _change(
    file_id: str, *, name: str, mime: str, parents: list[str], modified: str = "M1"
) -> dict[str, object]:
    return {
        "fileId": file_id,
        "removed": False,
        "file": _file(file_id, name=name, mime=mime, parents=parents, modified=modified),
    }


class _DriveMock:
    def __init__(
        self,
        *,
        start_token: str = "t1",
        new_token: str = "t2",
        changes: list[dict[str, object]] | None = None,
        files: dict[str, bytes] | None = None,
        meet_folder_id: str | None = None,
        changes_expired: bool = False,
        folder_files: dict[str, list[dict[str, object]]] | None = None,
    ) -> None:
        self.start_token = start_token
        self.new_token = new_token
        self.changes = changes or []
        self.files = files or {}
        self.meet_folder_id = meet_folder_id
        self.changes_expired = changes_expired
        self.folder_files = folder_files or {}
        self.downloaded: set[str] = set()

    def _handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        if path.endswith("/changes/startPageToken"):
            return httpx.Response(200, json={"startPageToken": self.start_token})
        if path.endswith("/changes"):
            if self.changes_expired:
                return httpx.Response(410, json={"error": {"code": 410, "message": "expired"}})
            return httpx.Response(
                200, json={"changes": self.changes, "newStartPageToken": self.new_token}
            )
        export = re.search(r"/files/([^/?]+)/export$", path)
        if export:
            fid = export.group(1)
            self.downloaded.add(fid)
            return httpx.Response(200, content=self.files.get(fid, b""))
        media = re.search(r"/files/([^/?]+)$", path)
        if media and params.get("alt") == "media":
            fid = media.group(1)
            self.downloaded.add(fid)
            return httpx.Response(200, content=self.files.get(fid, b""))
        if path.endswith("/files"):
            q = params.get("q") or ""
            in_parents = re.search(r"'([^']+)' in parents", q)
            if in_parents:  # list_folder_files (bounded resync)
                return httpx.Response(
                    200, json={"files": self.folder_files.get(in_parents.group(1), [])}
                )
            if self.meet_folder_id:  # folder search (Meet Recordings)
                return httpx.Response(
                    200, json={"files": [{"id": self.meet_folder_id, "name": "Meet Recordings"}]}
                )
            return httpx.Response(200, json={"files": []})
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
            resource="drive",
            cursor=cursor,
            last_synced_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await session.flush()


async def _gdrive_items(session: AsyncSession) -> list[Item]:
    return list(
        (await session.execute(select(Item).where(Item.source == "gdrive"))).scalars().all()
    )


# ---------------------------------------------------------------------------


async def test_drive_baseline(session_factory: async_sessionmaker[AsyncSession]) -> None:
    mock = _DriveMock(start_token="START")
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.baseline is True and result.new_cursor == "START"
        state = (
            await session.execute(select(SyncState).where(SyncState.resource == "drive"))
        ).scalar_one()
        assert state.cursor == "START"


async def test_deal_folder_file_ingested(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _DriveMock(
        changes=[_change("f1", name="contract.txt", mime="text/plain", parents=["FOLDER1"])],
        files={"f1": b"Project Falcon purchase agreement. The price is $100m."},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER1", MAILBOX)
        await _seed_cursor(session, "t1")
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.ingested == 1
        items = await _gdrive_items(session)
        assert len(items) == 1 and items[0].source_ref == "f1" and items[0].status == "ready"
        assert "f1" in mock.downloaded


async def test_drive_dedup_unchanged(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _DriveMock(
        new_token="t2",
        changes=[_change("f1", name="contract.txt", mime="text/plain", parents=["FOLDER1"])],
        files={"f1": b"Purchase agreement body."},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER1", MAILBOX)
        await _seed_cursor(session, "t1")
        await session.flush()
        async with mock.client() as client:
            first = await drive_sync.poll_drive(session, conn, http_client=client)
            second = await drive_sync.poll_drive(session, conn, http_client=client)
        assert first.ingested == 1
        assert second.ingested == 0 and second.skipped == 1
        assert len(await _gdrive_items(session)) == 1


async def test_drive_changed_file_replaced(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER1", MAILBOX)
        await _seed_cursor(session, "t1")
        await session.flush()

        v1 = _DriveMock(
            new_token="t2",
            changes=[
                _change("f1", name="c.txt", mime="text/plain", parents=["FOLDER1"], modified="M1")
            ],
            files={"f1": b"Version one of the agreement."},
        )
        async with v1.client() as client:
            await drive_sync.poll_drive(session, conn, http_client=client)

        v2 = _DriveMock(
            new_token="t3",
            changes=[
                _change("f1", name="c.txt", mime="text/plain", parents=["FOLDER1"], modified="M2")
            ],
            files={"f1": b"Version two, amended price."},
        )
        async with v2.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)

        assert result.ingested == 1  # replaced
        items = await _gdrive_items(session)
        assert len(items) == 1
        assert items[0].item_metadata.get("drive_modified") == "M2"


async def test_drive_changes_expiry_resyncs_not_wedges(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # An expired pageToken (410) must re-baseline + bounded-resync the watched folder,
    # not wedge by re-issuing the dead token. The folder's current file is ingested.
    mock = _DriveMock(
        start_token="FRESH",
        changes_expired=True,
        folder_files={
            "FOLDER1": [_file("f9", name="amended.txt", mime="text/plain", parents=["FOLDER1"])]
        },
        files={"f9": b"Resynced purchase agreement, amended price."},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        await drive_sync.register_deal_folder(session, deal_id, "FOLDER1", MAILBOX)
        await _seed_cursor(session, "stale-dead-token")
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.resynced is True
        assert result.ingested == 1
        items = await _gdrive_items(session)
        assert len(items) == 1 and items[0].source_ref == "f9"
        state = (
            await session.execute(select(SyncState).where(SyncState.resource == "drive"))
        ).scalar_one()
        assert state.cursor == "FRESH"  # re-baselined, not the dead token


async def test_meet_transcript_two_matches_autolinks(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transcript = b"Attendees: alice@x.com, bob@x.com\nalice@x.com: hello\nbob@x.com: hi"
    mock = _DriveMock(
        meet_folder_id="MEET",
        changes=[
            _change(
                "t1",
                name="Sync - Transcript",
                mime="application/vnd.google-apps.document",
                parents=["MEET"],
            )
        ],
        files={"t1": transcript},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add_all(
            [
                DealParticipant(
                    deal_id=deal_id, email_address="alice@x.com", source="thread", policy="suggest"
                ),
                DealParticipant(
                    deal_id=deal_id, email_address="bob@x.com", source="thread", policy="suggest"
                ),
            ]
        )
        await _seed_cursor(session, "t1")
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.transcripts_linked == 1
        item = (await session.execute(select(Item).where(Item.source == "gdrive"))).scalar_one()
        # linked to the deal
        from alatris.models.links import ItemEntityLink

        link = (
            await session.execute(
                select(ItemEntityLink).where(
                    ItemEntityLink.item_id == item.id,
                    ItemEntityLink.link_type == "belongs_to_deal",
                )
            )
        ).scalar_one()
        assert link.entity_id == deal_id


async def test_meet_transcript_one_match_suggests(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transcript = b"Attendees: alice@x.com, stranger@y.com\nalice@x.com: hello\nstranger@y.com: hi"
    mock = _DriveMock(
        meet_folder_id="MEET",
        changes=[
            _change(
                "t2",
                name="Call - Transcript",
                mime="application/vnd.google-apps.document",
                parents=["MEET"],
            )
        ],
        files={"t2": transcript},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        deal_id = await _deal(session)
        session.add(
            DealParticipant(
                deal_id=deal_id, email_address="alice@x.com", source="thread", policy="suggest"
            )
        )
        await _seed_cursor(session, "t1")
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.transcripts_suggested == 1
        suggestion = (await session.execute(select(ScopeSuggestion))).scalar_one()
        assert suggestion.provider == "gdrive" and suggestion.deal_id == deal_id
        assert set(suggestion.preview.keys()) == {"sender", "subject", "date"}


async def test_file_in_unwatched_folder_ignored(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mock = _DriveMock(
        changes=[_change("x1", name="random.txt", mime="text/plain", parents=["OTHER"])],
        files={"x1": b"unrelated"},
    )
    async with session_factory() as session:
        conn = _connection()
        session.add(conn)
        await _deal(session)
        await _seed_cursor(session, "t1")
        await session.flush()
        async with mock.client() as client:
            result = await drive_sync.poll_drive(session, conn, http_client=client)
        assert result.ignored == 1
        assert len(await _gdrive_items(session)) == 0
        assert "x1" not in mock.downloaded
