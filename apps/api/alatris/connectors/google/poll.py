"""Ongoing Gmail sync (Phase 4 §2.5) — new mail flows in automatically.

Polls ``users.history.list`` from the ``historyId`` stored in ``sync_state``; on
history expiry, falls back to a bounded full resync (the 100 most-recent messages).
Each new message is routed:

* on a **subscribed thread** → ingested into that deal;
* otherwise via ``scoping.route_message`` (participant policy → ingest+subscribe or
  suggestion; codename → suggestion; else **drop**).

Compliance: the routing decision reads **metadata only** (``messages.get?format=metadata``
— headers, never the body). The body (raw) is fetched **only** when a message is
actually scoped in (subscribed thread or auto-ingest). Suggestions store
sender/subject/date only. Read-only scopes throughout.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from celery.schedules import crontab
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.google import gmail, sync, tokens
from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.models.connection import Connection
from alatris.models.subscription import ConversationSubscription
from alatris.models.sync_state import SyncState
from alatris.scoping.engine import create_suggestion, route_message
from alatris.workers.celery_app import celery_app

_log = logging.getLogger("alatris.connectors.google.poll")

_PROVIDER = "gmail"
_RESOURCE = "mail"
_RESYNC_CAP = 100
# conversation_subscriptions.subscribed_via CHECK allows only these; route_message
# returns "participant", which we map to "manual" (the system auto-subscribed it).
_ALLOWED_SUBSCRIBED_VIA = {"bcc", "forward", "suggestion", "manual"}


@dataclass
class SyncResult:
    mailbox: str
    new_cursor: str | None = None
    ingested: int = 0
    suggested: int = 0
    dropped: int = 0
    skipped: int = 0
    resynced: bool = False
    baseline: bool = False


def _safe_subscribed_via(value: str | None) -> str:
    return value if value in _ALLOWED_SUBSCRIBED_VIA else "manual"


async def _get_sync_state(session: AsyncSession, mailbox: str) -> SyncState | None:
    return (
        await session.execute(
            select(SyncState).where(
                SyncState.provider == _PROVIDER,
                SyncState.mailbox == mailbox,
                SyncState.resource == _RESOURCE,
            )
        )
    ).scalar_one_or_none()


async def _write_cursor(session: AsyncSession, mailbox: str, history_id: str) -> None:
    state = await _get_sync_state(session, mailbox)
    now = datetime.now(UTC)
    if state is None:
        session.add(
            SyncState(
                provider=_PROVIDER,
                mailbox=mailbox,
                resource=_RESOURCE,
                cursor=str(history_id),
                last_synced_at=now,
            )
        )
    else:
        state.cursor = str(history_id)
        state.last_synced_at = now
    await session.flush()


async def _subscription_for_thread(
    session: AsyncSession, thread_id: str
) -> ConversationSubscription | None:
    return (
        await session.execute(
            select(ConversationSubscription).where(
                ConversationSubscription.provider == _PROVIDER,
                ConversationSubscription.conversation_ref == thread_id,
            )
        )
    ).scalar_one_or_none()


async def _handle_message(
    session: AsyncSession,
    connection: Connection,
    message_id: str,
    thread_id: str,
    access_token: str,
    result: SyncResult,
    http_client: object | None,
) -> None:
    """Route one new message; fetch the body only if it gets scoped in."""
    # 1) Already on a subscribed thread → ingest directly (body needed, it's scoped).
    subscription = await _subscription_for_thread(session, thread_id)
    if subscription is not None:
        raw = await gmail.get_message_raw(access_token, message_id, client=http_client)  # type: ignore[arg-type]
        if raw is None:
            result.skipped += 1
            return
        item_id, _ = await sync.ingest_raw_message(
            session, subscription.deal_id, raw, exclude_addresses={connection.account_email}
        )
        result.ingested += 1 if item_id else 0
        result.skipped += 0 if item_id else 1
        return

    # 2) Not subscribed → route on METADATA ONLY (headers; the body is never fetched
    #    here, so a non-scoped message's content is neither read nor stored).
    metadata = await gmail.get_message_metadata(access_token, message_id, client=http_client)  # type: ignore[arg-type]
    if metadata is None:
        result.skipped += 1  # message vanished between the history record and the fetch
        return
    mail = parse_mail(gmail.metadata_to_headers_bytes(metadata))
    decision = await route_message(session, mail)

    if decision.action == "ingest" and decision.deal_id is not None:
        raw = await gmail.get_message_raw(access_token, message_id, client=http_client)  # type: ignore[arg-type]
        if raw is None:
            result.skipped += 1
            return
        item_id, _ = await sync.ingest_raw_message(
            session, decision.deal_id, raw, exclude_addresses={connection.account_email}
        )
        if item_id:
            result.ingested += 1
            # Subscribe the new thread so future replies on it auto-ingest.
            await sync.ensure_subscription(
                session,
                decision.deal_id,
                connection.account_email,
                thread_id,
                subscribed_via=_safe_subscribed_via(decision.subscribed_via),
            )
        else:
            result.skipped += 1
    elif decision.action == "suggest" and decision.deal_id is not None:
        # Metadata-only preview; the body is never persisted.
        await create_suggestion(
            session,
            decision.deal_id,
            mail,
            decision.reason or "participant_match",
            provider=_PROVIDER,
        )
        result.suggested += 1
    else:
        result.dropped += 1  # nothing persisted


async def poll_connection(
    session: AsyncSession,
    connection: Connection,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
    resync_cap: int = _RESYNC_CAP,
) -> SyncResult:
    """Poll one Google connection for new mail and route it. Advances sync_state."""
    result = SyncResult(mailbox=connection.account_email)
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )

    state = await _get_sync_state(session, connection.account_email)
    if state is None or not state.cursor:
        # First connect: store the current historyId as the baseline (no historical
        # backfill — that's the separate wizard).
        baseline = await gmail.get_profile_history_id(access_token, client=http_client)  # type: ignore[arg-type]
        await _write_cursor(session, connection.account_email, baseline)
        result.baseline = True
        result.new_cursor = baseline
        return result

    try:
        refs, new_history_id = await gmail.list_history(
            access_token,
            state.cursor,
            client=http_client,  # type: ignore[arg-type]
        )
    except gmail.HistoryExpired:
        result.resynced = True
        refs = await gmail.list_recent_message_ids(access_token, resync_cap, client=http_client)  # type: ignore[arg-type]
        new_history_id = await gmail.get_profile_history_id(access_token, client=http_client)  # type: ignore[arg-type]

    seen: set[str] = set()
    for message_id, thread_id in refs:
        if message_id in seen:
            continue
        seen.add(message_id)
        await _handle_message(
            session, connection, message_id, thread_id, access_token, result, http_client
        )

    await _write_cursor(session, connection.account_email, new_history_id)
    result.new_cursor = new_history_id
    return result


async def _sync_all_connections() -> list[dict[str, object]]:
    """Poll every active Google connection (used by the Celery beat task)."""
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
                summaries.append(vars(await poll_connection(session, connection)))
            except Exception as exc:  # noqa: BLE001 - one bad mailbox must not stop the rest
                _log.warning("gmail sync failed for %s: %s", connection.account_email, exc)
        await session.commit()
    return summaries


@celery_app.task(name="alatris.sync_gmail")  # type: ignore[untyped-decorator]
def sync_gmail() -> list[dict[str, object]]:
    """Celery task: poll all active Google connections for new mail."""
    return asyncio.run(_sync_all_connections())


@celery_app.on_after_finalize.connect  # type: ignore[untyped-decorator]
def _register_gmail_sync_beat(sender: object, **_: object) -> None:
    """Self-register the periodic sync (every 3 min) without editing the beat config."""
    sender.add_periodic_task(  # type: ignore[attr-defined]
        crontab(minute="*/3"), sync_gmail.s(), name="gmail-ongoing-sync"
    )
