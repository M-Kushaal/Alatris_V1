"""Inbound webhooks (Phase 4 §2.3): provider-agnostic ingest mailbox.

Security is non-negotiable here (hard no-go conditions):
- DKIM and SPF must pass (read from Authentication-Results headers).
- The envelope sender must belong to a registered ``connections`` account.
- Replays (same Message-ID) collapse to a single item.
A failed security check returns 403 and writes an audit row; nothing is ingested.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.ingest_mailbox.ingest import find_item_by_message_id, ingest_mail_item
from alatris.connectors.ingest_mailbox.parser import parse_mail
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.models.connection import Connection
from alatris.models.subscription import ConversationSubscription
from alatris.scoping.engine import find_deal_by_address, upsert_participants
from alatris.services.audit import write_audit

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])


@router.post("/ingest-mail")
async def ingest_mail(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str]:
    """Accept raw RFC822, verify it, and ingest the explicitly-scoped message."""
    raw = await request.body()
    mail = parse_mail(raw)

    if not mail.message_id:
        raise ProblemException(status=400, title="Bad request", detail="Missing Message-ID.")

    # Idempotency: a Message-ID we've already ingested is a no-op (replay-safe).
    existing = await find_item_by_message_id(session, mail.message_id)
    if existing is not None:
        return {"status": "duplicate", "item_id": str(existing.id)}

    # Security: DKIM + SPF must pass.
    if not (mail.dkim_pass and mail.spf_pass):
        await write_audit(
            session,
            actor="webhook",
            action="ingest_rejected",
            target_type="mail",
            target_id=mail.message_id,
            detail={"reason": "dkim_spf_failed"},
        )
        await session.commit()  # persist the audit row before the request aborts
        raise ProblemException(
            status=403, title="Forbidden", detail="DKIM/SPF verification failed."
        )

    # Security: envelope sender must be a registered connection account.
    connection = (
        await session.execute(
            select(Connection).where(
                Connection.account_email == mail.envelope_sender,
                Connection.status == "active",
            )
        )
    ).scalar_one_or_none()
    if connection is None:
        await write_audit(
            session,
            actor="webhook",
            action="ingest_rejected",
            target_type="mail",
            target_id=mail.message_id,
            detail={"reason": "unregistered_sender", "sender": mail.envelope_sender},
        )
        await session.commit()  # persist the audit row before the request aborts
        raise ProblemException(
            status=403, title="Forbidden", detail="Unregistered envelope sender."
        )

    # Resolve the deal from the ingest address in To/Cc.
    deal_id = None
    for address in [*mail.to_addrs, *mail.cc_addrs]:
        deal_id = await find_deal_by_address(session, address)
        if deal_id is not None:
            break
    if deal_id is None:
        raise ProblemException(
            status=404, title="No deal", detail="No deal ingest address on the message."
        )

    item = await ingest_mail_item(
        session,
        deal_id,
        raw=raw,
        message_id=mail.message_id,
        filename=f"{mail.subject or 'email'}.eml",
        source="ingest_mailbox",
    )

    # Forwarded one-off: ingest only, no subscription. Otherwise subscribe the
    # conversation and register participants so future replies propagate scope.
    if not mail.is_forward:
        conversation_ref = mail.references[0] if mail.references else mail.message_id
        session.add(
            ConversationSubscription(
                deal_id=deal_id,
                provider=connection.provider,
                mailbox=connection.account_email,
                conversation_ref=conversation_ref,
                subscribed_via="bcc",
            )
        )
        await upsert_participants(session, deal_id, mail.participants)
        await write_audit(
            session,
            actor="webhook",
            action="subscribe_conversation",
            target_type="deal",
            target_id=str(deal_id),
            detail={"via": "bcc", "conversation_ref": conversation_ref},
        )

    return {"status": "ingested", "item_id": str(item.id)}
