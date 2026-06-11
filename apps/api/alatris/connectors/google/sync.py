"""Google thread resolve + fetch → ingest (Phase 4 §2.5).

Reuses the EXISTING machinery — the ingest-mailbox MIME parser, ``ingest_mail_item``
(which stores raw, links the deal, and runs the full extract→classify→chunk→embed
pipeline, spawning attachment child items), Message-ID dedup, and the scoping
participant upsert. No parallel pipeline.

Provider naming note: a Google *connection* row uses provider ``google`` (its CHECK
constraint), while a *conversation_subscription* and the ingested *item source* use
``gmail`` (their CHECK constraints). Both are honoured below.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.google import gmail, tokens
from alatris.connectors.ingest_mailbox.ingest import (
    dedup_canonical,
    find_item_by_message_id,
    ingest_mail_item,
)
from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.models.connection import Connection
from alatris.models.subscription import ConversationSubscription
from alatris.scoping.engine import upsert_participants

_log = logging.getLogger("alatris.connectors.google")

_SUBSCRIPTION_PROVIDER = "gmail"  # conversation_subscriptions.provider CHECK
_ITEM_SOURCE = "gmail"  # items.source for the canonical Gmail copy


@dataclass
class ThreadIngestResult:
    thread_id: str
    ingested: int = 0
    skipped: int = 0
    deduped: int = 0
    item_ids: list[str] = field(default_factory=list)


async def ensure_subscription(
    session: AsyncSession,
    deal_id: uuid.UUID,
    mailbox: str,
    thread_id: str,
    *,
    subscribed_via: str = "manual",
) -> ConversationSubscription:
    """Create (idempotently) the deal's subscription to a Gmail thread."""
    existing = (
        await session.execute(
            select(ConversationSubscription).where(
                ConversationSubscription.provider == _SUBSCRIPTION_PROVIDER,
                ConversationSubscription.mailbox == mailbox,
                ConversationSubscription.conversation_ref == thread_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    sub = ConversationSubscription(
        deal_id=deal_id,
        provider=_SUBSCRIPTION_PROVIDER,
        mailbox=mailbox,
        conversation_ref=thread_id,
        subscribed_via=subscribed_via,
    )
    session.add(sub)
    await session.flush()
    return sub


async def resolve_thread(
    session: AsyncSession,
    connection: Connection,
    rfc822_message_id: str,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
) -> str | None:
    """Resolve a Gmail threadId from an RFC822 Message-ID (via Gmail search)."""
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )
    return await gmail.resolve_thread_id(access_token, rfc822_message_id, client=http_client)  # type: ignore[arg-type]


async def ingest_raw_message(
    session: AsyncSession,
    deal_id: uuid.UUID,
    raw: bytes,
    *,
    exclude_addresses: set[str] | None = None,
) -> tuple[str | None, int]:
    """Ingest one raw RFC822 message into a deal via the existing pipeline.

    Dedups by RFC822 Message-ID (an existing canonical ``gmail`` copy is skipped);
    registers the message's participants on the deal. ``exclude_addresses`` are
    dropped from participant registration — used to exclude the connected mailbox's
    own address, which is on every message and is not a deal-specific routing signal.
    Returns ``(item_id or None if skipped, count of provisional copies removed)``.
    """
    mail = parse_mail(raw)
    if not mail.message_id:
        return None, 0
    existing = await find_item_by_message_id(session, mail.message_id)
    if existing is not None and existing.source == _ITEM_SOURCE:
        return None, 0  # canonical Gmail copy already present → dedup
    item = await ingest_mail_item(
        session,
        deal_id,
        raw=raw,
        message_id=mail.message_id,
        filename=f"{mail.subject or 'email'}.eml",
        source=_ITEM_SOURCE,
    )
    # Canonical wins: drop any provisional copies sharing this Message-ID.
    deduped = await dedup_canonical(session, mail.message_id, item.id)
    excluded = {a.lower() for a in (exclude_addresses or set())}
    participants = [p for p in mail.participants if p.lower() not in excluded]
    if participants:
        await upsert_participants(session, deal_id, participants)
    return str(item.id), deduped


async def fetch_and_ingest_thread(
    session: AsyncSession,
    connection: Connection,
    deal_id: uuid.UUID,
    thread_id: str,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
    subscribed_via: str = "manual",
) -> ThreadIngestResult:
    """Fetch every message in a Gmail thread and ingest it via the existing pipeline.

    Each message → an item (``source='gmail'``) through ``ingest_raw_message`` (which
    runs extract→classify→chunk→embed and spawns attachment child items, dedups by
    Message-ID, and registers participants). Ensures the deal's thread subscription.
    """
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )
    raw_messages = await gmail.get_thread_raw_messages(access_token, thread_id, client=http_client)  # type: ignore[arg-type]

    await ensure_subscription(
        session, deal_id, connection.account_email, thread_id, subscribed_via=subscribed_via
    )

    result = ThreadIngestResult(thread_id=thread_id)
    for raw in raw_messages:
        item_id, deduped = await ingest_raw_message(
            session, deal_id, raw, exclude_addresses={connection.account_email}
        )
        if item_id is None:
            result.skipped += 1
            continue
        result.ingested += 1
        result.deduped += deduped
        result.item_ids.append(item_id)
    return result


async def resolve_and_fetch_thread(
    session: AsyncSession,
    connection: Connection,
    deal_id: uuid.UUID,
    rfc822_message_id: str,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
    subscribed_via: str = "manual",
) -> ThreadIngestResult | None:
    """Resolve a Message-ID to its thread, then fetch + ingest the whole thread."""
    thread_id = await resolve_thread(
        session, connection, rfc822_message_id, http_client=http_client, redis_client=redis_client
    )
    if thread_id is None:
        _log.info("no Gmail thread found for message-id %s", rfc822_message_id)
        return None
    return await fetch_and_ingest_thread(
        session,
        connection,
        deal_id,
        thread_id,
        http_client=http_client,
        redis_client=redis_client,
        subscribed_via=subscribed_via,
    )
