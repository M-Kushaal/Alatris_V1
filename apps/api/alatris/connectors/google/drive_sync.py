"""Drive watched folders + Meet transcripts (Phase 4 §2.5) — the last Google piece.

* **Deal folders:** a registered folder is watched via the Drive changes API; new and
  changed files in it become items through the EXISTING pipeline, deduped by file id
  (a changed file replaces its prior item).
* **Meet transcripts:** files in the "Meet Recordings" folder become transcript items;
  attendees are matched to deal participants — auto-link ``belongs_to_deal`` when ≥2
  match a deal, else a suggestion (spec §2.5).

Read-only scopes only. Folder→deal registration reuses ``conversation_subscriptions``
(namespaced ``drive:<folderId>``) so there's no schema change. ``scoping`` helpers are
called, not edited. The beat task self-registers like the Gmail sync.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from celery.schedules import crontab
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.google import drive, tokens
from alatris.connectors.ingest_mailbox.parser import ParsedMail
from alatris.core.storage import get_object_store
from alatris.models.connection import Connection
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription
from alatris.models.sync_state import SyncState
from alatris.pipeline.detect import detect
from alatris.scoping.engine import create_suggestion
from alatris.workers.celery_app import celery_app

_log = logging.getLogger("alatris.connectors.google.drive")

_PROVIDER = "gmail"  # reuse conversation_subscriptions/sync_state provider CHECK
_DRIVE_RESOURCE = "drive"
_ITEM_SOURCE = "gdrive"
_FOLDER_PREFIX = "drive:"
_MEET_FOLDER_NAME = "Meet Recordings"
_TRANSCRIPT_MIN_MATCH = 2  # ≥2 attendees match a deal → auto-link, else suggestion
_RESYNC_CAP = 100  # bounded resync per watched folder on changes-token expiry
_DEAL_LINK_TYPE = "belongs_to_deal"
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


@dataclass
class DriveSyncResult:
    mailbox: str
    new_cursor: str | None = None
    ingested: int = 0
    transcripts_linked: int = 0
    transcripts_suggested: int = 0
    transcripts_unlinked: int = 0
    skipped: int = 0
    ignored: int = 0
    baseline: bool = False
    resynced: bool = False


def _safe_name(name: str) -> str:
    return name.replace("/", "_").replace("\\", "_").strip() or "file"


# -- folder registration (reuses conversation_subscriptions) ------------------


async def register_deal_folder(
    session: AsyncSession, deal_id: uuid.UUID, folder_id: str, mailbox: str
) -> ConversationSubscription:
    """Register a Drive folder as a watched deal folder (idempotent)."""
    ref = f"{_FOLDER_PREFIX}{folder_id}"
    existing = (
        await session.execute(
            select(ConversationSubscription).where(
                ConversationSubscription.provider == _PROVIDER,
                ConversationSubscription.mailbox == mailbox,
                ConversationSubscription.conversation_ref == ref,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    sub = ConversationSubscription(
        deal_id=deal_id,
        provider=_PROVIDER,
        mailbox=mailbox,
        conversation_ref=ref,
        subscribed_via="manual",
    )
    session.add(sub)
    await session.flush()
    return sub


async def watched_deal_folders(session: AsyncSession, mailbox: str) -> dict[str, uuid.UUID]:
    """Map ``folder_id -> deal_id`` for this mailbox's registered deal folders."""
    rows = (
        (
            await session.execute(
                select(ConversationSubscription).where(
                    ConversationSubscription.provider == _PROVIDER,
                    ConversationSubscription.mailbox == mailbox,
                    ConversationSubscription.conversation_ref.like(f"{_FOLDER_PREFIX}%"),
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.conversation_ref[len(_FOLDER_PREFIX) :]: row.deal_id for row in rows}


# -- file ingest (reuses detect + pipeline) -----------------------------------


async def _existing_drive_item(session: AsyncSession, file_id: str) -> Item | None:
    return (
        await session.execute(
            select(Item).where(Item.source == _ITEM_SOURCE, Item.source_ref == file_id)
        )
    ).scalar_one_or_none()


async def ingest_drive_file(
    session: AsyncSession,
    *,
    deal_id: uuid.UUID | None,
    file_id: str,
    name: str,
    mime_type: str,
    data: bytes,
    modified: str,
    item_type: str | None = None,
) -> tuple[str | None, str]:
    """Ingest a Drive file via the existing pipeline. Dedups by file id; a file whose
    ``modifiedTime`` changed replaces its prior item (FK cascade clears chunks/links).
    Returns ``(item_id or None, action)`` where action is ingested/replaced/skipped/
    unsupported.
    """
    existing = await _existing_drive_item(session, file_id)
    action = "ingested"
    if existing is not None:
        if (existing.item_metadata or {}).get("drive_modified") == modified:
            return None, "skipped"  # unchanged
        await session.delete(existing)  # changed → replace
        await session.flush()
        action = "replaced"

    # Google-native docs are exported to text/plain; detect/store on the real type
    # (the google-apps mime isn't a recognised format and would read as unsupported).
    effective_type = (
        "text/plain" if mime_type.startswith("application/vnd.google-apps") else mime_type
    )
    detection = detect(name, effective_type or None, data)
    if not detection.supported:
        return None, "unsupported"

    item = Item(
        item_type=item_type or detection.item_type,
        sub_type=None,
        data_layer="primary",
        source=_ITEM_SOURCE,
        source_ref=file_id,
        status="processing",
        item_metadata={
            "file_name": name,
            "content_type": effective_type,
            "drive_file_id": file_id,
            "drive_modified": modified,
        },
    )
    session.add(item)
    await session.flush()

    key = f"drive/{file_id}/{_safe_name(name)}"
    get_object_store().put(key, data, content_type=effective_type or "application/octet-stream")
    item.file_path = key
    if deal_id is not None:
        session.add(
            ItemEntityLink(
                item_id=item.id,
                entity_id=deal_id,
                link_type=_DEAL_LINK_TYPE,
                confidence=1.0,
                review_status="auto",
            )
        )
    await session.flush()

    from alatris.pipeline.runner import run_item_pipeline

    await run_item_pipeline(session, str(item.id))
    return str(item.id), action


# -- Meet transcript routing --------------------------------------------------


async def _deal_match_counts(session: AsyncSession, emails: set[str]) -> dict[uuid.UUID, int]:
    lowered = sorted({e.lower() for e in emails})
    if not lowered:
        return {}
    rows = (
        await session.execute(
            select(DealParticipant.deal_id, DealParticipant.email_address).where(
                DealParticipant.email_address.in_(lowered)
            )
        )
    ).all()
    counts: dict[uuid.UUID, int] = {}
    seen: set[tuple[uuid.UUID, str]] = set()
    for deal_id, email in rows:
        if (deal_id, email) in seen:
            continue
        seen.add((deal_id, email))
        counts[deal_id] = counts.get(deal_id, 0) + 1
    return counts


def _transcript_pseudo_mail(file_id: str, name: str, emails: set[str]) -> ParsedMail:
    ordered = sorted(emails)
    sender = ordered[0] if ordered else ""
    return ParsedMail(
        message_id=file_id,
        in_reply_to=None,
        references=[],
        from_addr=sender,
        to_addrs=ordered,
        cc_addrs=[],
        subject=name,
        body="",
        sent_at=None,
        envelope_sender=sender,
        dkim_pass=False,
        spf_pass=False,
        attachments=[],
    )


async def _handle_meet_transcript(
    session: AsyncSession,
    file_meta: dict[str, object],
    access_token: str,
    result: DriveSyncResult,
    http_client: object | None,
) -> None:
    file_id = str(file_meta.get("id") or "")
    name = str(file_meta.get("name") or "transcript")
    mime = str(file_meta.get("mimeType") or "")
    modified = str(file_meta.get("modifiedTime") or "")

    existing = await _existing_drive_item(session, file_id)
    if existing is not None and (existing.item_metadata or {}).get("drive_modified") == modified:
        result.skipped += 1
        return

    data = await drive.download_file(access_token, file_id, mime, client=http_client)  # type: ignore[arg-type]
    if data is None:
        result.skipped += 1
        return

    emails = set(_EMAIL_RE.findall(data.decode("utf-8", errors="replace")))
    counts = await _deal_match_counts(session, emails)
    best_deal: uuid.UUID | None = None
    best_count = 0
    for deal_id, count in counts.items():
        if count > best_count:
            best_deal, best_count = deal_id, count

    if best_deal is not None and best_count >= _TRANSCRIPT_MIN_MATCH:
        item_id, _ = await ingest_drive_file(
            session,
            deal_id=best_deal,
            file_id=file_id,
            name=name,
            mime_type=mime,
            data=data,
            modified=modified,
            item_type="transcript",
        )
        if item_id:
            result.transcripts_linked += 1
        return

    # <2 matches: ingest the transcript unlinked; suggest the best candidate if any.
    item_id, _ = await ingest_drive_file(
        session,
        deal_id=None,
        file_id=file_id,
        name=name,
        mime_type=mime,
        data=data,
        modified=modified,
        item_type="transcript",
    )
    if item_id is None:
        result.skipped += 1
        return
    if best_deal is not None and best_count >= 1:
        await create_suggestion(
            session,
            best_deal,
            _transcript_pseudo_mail(file_id, name, emails),
            "participant_match",
            provider=_ITEM_SOURCE,
        )
        result.transcripts_suggested += 1
    else:
        result.transcripts_unlinked += 1


# -- sync_state cursor (resource='drive') -------------------------------------


async def _get_sync_state(session: AsyncSession, mailbox: str) -> SyncState | None:
    return (
        await session.execute(
            select(SyncState).where(
                SyncState.provider == _PROVIDER,
                SyncState.mailbox == mailbox,
                SyncState.resource == _DRIVE_RESOURCE,
            )
        )
    ).scalar_one_or_none()


async def _write_cursor(session: AsyncSession, mailbox: str, cursor: str) -> None:
    state = await _get_sync_state(session, mailbox)
    now = datetime.now(UTC)
    if state is None:
        session.add(
            SyncState(
                provider=_PROVIDER,
                mailbox=mailbox,
                resource=_DRIVE_RESOURCE,
                cursor=str(cursor),
                last_synced_at=now,
            )
        )
    else:
        state.cursor = str(cursor)
        state.last_synced_at = now
    await session.flush()


async def _process_file(
    session: AsyncSession,
    file_meta: dict[str, Any],
    watched: dict[str, uuid.UUID],
    meet_folder_id: str | None,
    access_token: str,
    result: DriveSyncResult,
    http_client: object | None,
    seen: set[str],
) -> None:
    """Route one Drive file: watched deal folder → ingest; Meet Recordings → transcript."""
    if file_meta.get("trashed"):
        return
    file_id = str(file_meta.get("id") or "")
    if not file_id or file_id in seen:
        return
    seen.add(file_id)
    if file_meta.get("mimeType") == drive.FOLDER_MIME:
        return  # the folder itself, not a file
    parents = [str(p) for p in (file_meta.get("parents") or [])]

    deal_folder = next((watched[p] for p in parents if p in watched), None)
    if deal_folder is not None:
        data = await drive.download_file(
            access_token,
            file_id,
            str(file_meta.get("mimeType") or ""),
            client=http_client,  # type: ignore[arg-type]
        )
        if data is None:
            result.skipped += 1
            return
        _, action = await ingest_drive_file(
            session,
            deal_id=deal_folder,
            file_id=file_id,
            name=str(file_meta.get("name") or "file"),
            mime_type=str(file_meta.get("mimeType") or ""),
            data=data,
            modified=str(file_meta.get("modifiedTime") or ""),
        )
        if action in ("ingested", "replaced"):
            result.ingested += 1
        else:
            result.skipped += 1
    elif meet_folder_id and meet_folder_id in parents:
        await _handle_meet_transcript(session, file_meta, access_token, result, http_client)
    else:
        result.ignored += 1


async def poll_drive(
    session: AsyncSession,
    connection: Connection,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
) -> DriveSyncResult:
    """Poll Drive changes: watched deal folders → ingest; Meet Recordings → transcripts."""
    result = DriveSyncResult(mailbox=connection.account_email)
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )

    state = await _get_sync_state(session, connection.account_email)
    if state is None or not state.cursor:
        baseline = await drive.get_start_page_token(access_token, client=http_client)  # type: ignore[arg-type]
        await _write_cursor(session, connection.account_email, baseline)
        result.baseline = True
        result.new_cursor = baseline
        return result

    watched = await watched_deal_folders(session, connection.account_email)
    meet_folder_id = await drive.find_folder_id_by_name(
        access_token,
        _MEET_FOLDER_NAME,
        client=http_client,  # type: ignore[arg-type]
    )

    try:
        changes, new_cursor = await drive.list_changes(
            access_token,
            state.cursor,
            client=http_client,  # type: ignore[arg-type]
        )
        file_metas: list[dict[str, Any]] = [
            change["file"]
            for change in changes
            if not change.get("removed") and isinstance(change.get("file"), dict)
        ]
    except drive.ChangesExpired:
        # Expired pageToken: re-baseline (so future changes are captured) and bounded-
        # resync the watched folders so nothing from the gap is silently dropped,
        # instead of re-issuing the same dead token every poll forever.
        result.resynced = True
        new_cursor = await drive.get_start_page_token(access_token, client=http_client)  # type: ignore[arg-type]
        file_metas = []
        for folder_id in [*watched.keys(), *([meet_folder_id] if meet_folder_id else [])]:
            file_metas.extend(
                await drive.list_folder_files(
                    access_token,
                    folder_id,
                    limit=_RESYNC_CAP,
                    client=http_client,  # type: ignore[arg-type]
                )
            )

    seen: set[str] = set()
    for file_meta in file_metas:
        await _process_file(
            session, file_meta, watched, meet_folder_id, access_token, result, http_client, seen
        )

    await _write_cursor(session, connection.account_email, new_cursor)
    result.new_cursor = new_cursor
    return result


# -- Celery task + self-registering beat --------------------------------------


async def _sync_all_drive() -> list[dict[str, object]]:
    from alatris.core.db import get_sessionmaker

    sessionmaker = get_sessionmaker()
    summaries: list[dict[str, object]] = []
    async with sessionmaker() as session:
        connections = (
            (
                await session.execute(
                    select(Connection).where(
                        Connection.provider == "google", Connection.status == "active"
                    )
                )
            )
            .scalars()
            .all()
        )
        for connection in connections:
            try:
                summaries.append(vars(await poll_drive(session, connection)))
            except Exception as exc:  # noqa: BLE001 - one bad mailbox must not stop the rest
                _log.warning("drive sync failed for %s: %s", connection.account_email, exc)
        await session.commit()
    return summaries


@celery_app.task(name="alatris.sync_drive")  # type: ignore[untyped-decorator]
def sync_drive() -> list[dict[str, object]]:
    """Celery task: poll all active Google connections' Drive changes."""
    return asyncio.run(_sync_all_drive())


@celery_app.on_after_finalize.connect  # type: ignore[untyped-decorator]
def _register_drive_sync_beat(sender: object, **_: object) -> None:
    """Self-register the periodic Drive sync (every 5 min)."""
    sender.add_periodic_task(  # type: ignore[attr-defined]
        crontab(minute="*/5"), sync_drive.s(), name="drive-ongoing-sync"
    )
