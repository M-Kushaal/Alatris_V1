"""Microsoft conversation resolve + fetch → ingest (Phase 4 §2.4).

Reuses the EXISTING machinery — the ingest-mailbox MIME parser, ``ingest_mail_item``
(store raw, link the deal, run extract→classify→chunk→embed, spawn attachment child
items), Message-ID dedup, and the scoping participant upsert. No parallel pipeline.

A Microsoft *connection* row and its *conversation_subscription* + ingested *item
source* all use provider/source ``msgraph`` (the CHECK constraints allow it).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.ingest_mailbox.ingest import (
    dedup_canonical,
    find_item_by_message_id,
    ingest_mail_item,
)
from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.connectors.msgraph import mail, tokens
from alatris.models.connection import Connection
from alatris.models.subscription import ConversationSubscription
from alatris.scoping.engine import upsert_participants

_log = logging.getLogger("alatris.connectors.msgraph")

_PROVIDER = "msgraph"  # conversation_subscriptions.provider CHECK
_ITEM_SOURCE = "msgraph"  # items.source for the canonical Microsoft copy


@dataclass
class ThreadIngestResult:
    conversation_id: str
    ingested: int = 0
    skipped: int = 0
    deduped: int = 0
    item_ids: list[str] = field(default_factory=list)


async def ensure_subscription(
    session: AsyncSession,
    deal_id: uuid.UUID,
    mailbox: str,
    conversation_id: str,
    *,
    subscribed_via: str = "manual",
) -> ConversationSubscription:
    """Create (idempotently) the deal's subscription to a Microsoft conversation."""
    existing = (
        await session.execute(
            select(ConversationSubscription).where(
                ConversationSubscription.provider == _PROVIDER,
                ConversationSubscription.mailbox == mailbox,
                ConversationSubscription.conversation_ref == conversation_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    sub = ConversationSubscription(
        deal_id=deal_id,
        provider=_PROVIDER,
        mailbox=mailbox,
        conversation_ref=conversation_id,
        subscribed_via=subscribed_via,
    )
    session.add(sub)
    await session.flush()
    return sub


async def resolve_conversation(
    session: AsyncSession,
    connection: Connection,
    rfc822_message_id: str,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
) -> str | None:
    """Resolve a Graph conversationId from an RFC822 Message-ID."""
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )
    return await mail.resolve_conversation_id(access_token, rfc822_message_id, client=http_client)  # type: ignore[arg-type]


async def ingest_raw_message(
    session: AsyncSession,
    deal_id: uuid.UUID,
    raw: bytes,
    *,
    exclude_addresses: set[str] | None = None,
) -> tuple[str | None, int]:
    """Ingest one raw RFC822 message into a deal via the existing pipeline.

    Dedups by RFC822 Message-ID (an existing canonical ``msgraph`` copy is skipped);
    registers the message's participants on the deal. ``exclude_addresses`` are
    dropped from participant registration — used to exclude the connected mailbox's
    own address, which is on every message and is not a deal-specific routing signal.
    Returns ``(item_id or None if skipped, count of provisional copies removed)``.
    """
    parsed = parse_mail(raw)
    if not parsed.message_id:
        return None, 0
    existing = await find_item_by_message_id(session, parsed.message_id)
    if existing is not None and existing.source == _ITEM_SOURCE:
        return None, 0  # canonical Microsoft copy already present → dedup
    item = await ingest_mail_item(
        session,
        deal_id,
        raw=raw,
        message_id=parsed.message_id,
        filename=f"{parsed.subject or 'email'}.eml",
        source=_ITEM_SOURCE,
    )
    # Canonical wins: drop any provisional copies sharing this Message-ID.
    deduped = await dedup_canonical(session, parsed.message_id, item.id)
    excluded = {a.lower() for a in (exclude_addresses or set())}
    participants = [p for p in parsed.participants if p.lower() not in excluded]
    if participants:
        await upsert_participants(session, deal_id, participants)
    return str(item.id), deduped


async def fetch_and_ingest_thread(
    session: AsyncSession,
    connection: Connection,
    deal_id: uuid.UUID,
    conversation_id: str,
    *,
    http_client: object | None = None,
    redis_client: object | None = None,
    subscribed_via: str = "manual",
) -> ThreadIngestResult:
    """Fetch every message in a conversation and ingest it via the existing pipeline."""
    access_token = await tokens.get_valid_access_token(
        session, connection, http_client=http_client, redis_client=redis_client
    )
    raw_messages = await mail.get_thread_raw_messages(
        access_token,
        conversation_id,
        client=http_client,  # type: ignore[arg-type]
    )

    await ensure_subscription(
        session, deal_id, connection.account_email, conversation_id, subscribed_via=subscribed_via
    )

    result = ThreadIngestResult(conversation_id=conversation_id)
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
    """Resolve a Message-ID to its conversation, then fetch + ingest the whole thread."""
    conversation_id = await resolve_conversation(
        session, connection, rfc822_message_id, http_client=http_client, redis_client=redis_client
    )
    if conversation_id is None:
        _log.info("no Microsoft conversation found for message-id %s", rfc822_message_id)
        return None
    return await fetch_and_ingest_thread(
        session,
        connection,
        deal_id,
        conversation_id,
        http_client=http_client,
        redis_client=redis_client,
        subscribed_via=subscribed_via,
    )
