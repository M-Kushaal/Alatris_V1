"""Ongoing Microsoft mail sync (Phase 4 §2.4) — new mail flows in automatically.

Polls ``/me/mailFolders/inbox/messages/delta`` from the opaque deltaLink stored in
``sync_state``; on delta expiry (Graph 410), falls back to a bounded resync (the
100 most-recent messages) and re-baselines the deltaLink. Each new message is routed:

* on a **subscribed conversation** → ingested into that deal;
* otherwise via ``scoping.route_message`` (participant policy → ingest+subscribe or
  suggestion; codename → suggestion; else **drop**).

Compliance: the routing decision reads **metadata only** (``$select`` header fields,
never the body). The body (``$value``) is fetched **only** when a message is actually
scoped in. Suggestions store sender/subject/date only. Read-only scopes throughout.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from celery.schedules import crontab
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.connectors.msgraph import mail, sync, tokens
from alatris.models.connection import Connection
from alatris.models.subscription import ConversationSubscription
from alatris.models.sync_state import SyncState
from alatris.scoping.engine import create_suggestion, route_message
from alatris.workers.celery_app import celery_app

_log = logging.getLogger("alatris.connectors.msgraph.poll")

_PROVIDER = "msgraph"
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


async def _write_cursor(session: AsyncSession, mailbox: str, cursor: str) -> None:
    state = await _get_sync_state(session, mailbox)
    now = datetime.now(UTC)
    if state is None:
        session.add(
            SyncState(
                provider=_PROVIDER,
                mailbox=mailbox,
                resource=_RESOURCE,
                cursor=str(cursor),
                last_synced_at=now,
            )
        )
    else:
        state.cursor = str(cursor)
        state.last_synced_at = now
    await session.flush()


async def _subscription_for_conversation(
    session: AsyncSession, conversation_id: str
) -> ConversationSubscription | None:
    return (
        await session.execute(
            select(ConversationSubscription).where(
                ConversationSubscription.provider == _PROVIDER,
                ConversationSubscription.conversation_ref == conversation_id,
            )
        )
    ).scalar_one_or_none()


async def _handle_message(
    session: AsyncSession,
    connection: Connection,
    message_id: str,
    conversation_id: str,
    access_token: str,
    result: SyncResult,
    http_client: object | None,
) -> None:
    """Route one new message; fetch the body only if it gets scoped in."""
    # 1) Already on a subscribed conversation → ingest directly (body is scoped).
    subscription = await _subscription_for_conversation(session, conversation_id)
    if subscription is not None:
        raw = await mail.get_message_raw(access_token, message_id, client=http_client)  # type: ignore[arg-type]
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
    metadata = await mail.get_message_metadata(access_token, message_id, client=http_client)  # type: ignore[arg-type]
    if metadata is None:
        result.skipped += 1  # message vanished between the delta record and the fetch
        return
    parsed = parse_mail(mail.metadata_to_headers_bytes(metadata))
    decision = await route_message(session, parsed)

    if decision.action == "ingest" and decision.deal_id is not None:
        raw = await mail.get_message_raw(access_token, message_id, client=http_client)  # type: ignore[arg-type]
        if raw is None:
            result.skipped += 1
            return
        item_id, _ = await sync.ingest_raw_message(
            session, decision.deal_id, raw, exclude_addresses={connection.account_email}
        )
        if item_id:
            result.ingested += 1
            # Subscribe the new conversation so future replies on it auto-ingest.
            await sync.ensure_subscription(
                session,
                decision.deal_id,
                connection.account_email,
                conversation_id,
                subscribed_via=_safe_subscribed_via(decision.subscribed_via),
            )
        else:
            result.skipped += 1
    elif decision.action == "suggest" and decision.deal_id is not None:
        # Metadata-only preview; the body is never persisted.
        await create_suggestion(
            session,
            decision.deal_id,
            parsed,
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
    """Poll one Microsoft connection for new mail and route it. Advances sync_state."""
    result = SyncResult(mailbox=connection.account_email)
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )

    state = await _get_sync_state(session, connection.account_email)
    if state is None or not state.cursor:
        # First connect: store the current deltaLink as the baseline (no historical
        # backfill — that's the separate wizard).
        baseline = await mail.delta_baseline(access_token, client=http_client)  # type: ignore[arg-type]
        await _write_cursor(session, connection.account_email, baseline)
        result.baseline = True
        result.new_cursor = baseline
        return result

    try:
        refs, new_cursor = await mail.list_delta(
            access_token,
            state.cursor,
            client=http_client,  # type: ignore[arg-type]
        )
    except mail.DeltaExpired:
        result.resynced = True
        refs = await mail.list_recent_message_ids(access_token, resync_cap, client=http_client)  # type: ignore[arg-type]
        new_cursor = await mail.delta_baseline(access_token, client=http_client)  # type: ignore[arg-type]

    seen: set[str] = set()
    for message_id, conversation_id in refs:
        if message_id in seen:
            continue
        seen.add(message_id)
        await _handle_message(
            session, connection, message_id, conversation_id, access_token, result, http_client
        )

    await _write_cursor(session, connection.account_email, new_cursor)
    result.new_cursor = new_cursor
    return result


async def _sync_all_connections() -> list[dict[str, object]]:
    """Poll every active Microsoft connection (used by the Celery beat task)."""
    from alatris.core.db import get_sessionmaker

    sessionmaker = get_sessionmaker()
    summaries: list[dict[str, object]] = []
    async with sessionmaker() as session:
        connections = (
            (
                await session.execute(
                    select(Connection).where(
                        Connection.provider == _PROVIDER, Connection.status == "active"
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
                _log.warning("msgraph mail sync failed for %s: %s", connection.account_email, exc)
        await session.commit()
    return summaries


@celery_app.task(name="alatris.sync_msgraph_mail")  # type: ignore[untyped-decorator]
def sync_msgraph_mail() -> list[dict[str, object]]:
    """Celery task: poll all active Microsoft connections for new mail."""
    return asyncio.run(_sync_all_connections())


@celery_app.on_after_finalize.connect  # type: ignore[untyped-decorator]
def _register_msgraph_mail_beat(sender: object, **_: object) -> None:
    """Self-register the periodic sync (every 3 min) without editing the beat config."""
    sender.add_periodic_task(  # type: ignore[attr-defined]
        crontab(minute="*/3"), sync_msgraph_mail.s(), name="msgraph-mail-ongoing-sync"
    )
