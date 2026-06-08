"""Scoping logic (Phase 4 §2.6) — the compliance heart.

Every synced message that is NOT already on a subscribed conversation is routed,
in strict order:

1. **Participant propagation** — if the sender or any recipient is a known deal
   participant, honour that participant's policy (``auto_ingest`` → ingest +
   subscribe; ``suggest`` → suggestion).
2. **Suggestion classifier** — metadata ONLY (sender, subject, attachment names &
   count; never the body) matched against active deal codenames → suggestion.
3. **Drop** — nothing persisted, nothing logged beyond a counter.

Suggestions store a preview of sender/subject/date ONLY: message content is never
persisted until a human accepts (the hard no-go of this phase).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.ingest_mailbox.parser import ParsedMail
from alatris.core.config import get_settings
from alatris.models.entity import Entity
from alatris.models.ingest_address import IngestAddress
from alatris.models.participant import DealParticipant
from alatris.models.suggestion import ScopeSuggestion

Action = Literal["ingest", "suggest", "drop"]


@dataclass(frozen=True)
class RoutingDecision:
    action: Action
    deal_id: uuid.UUID | None = None
    subscribed_via: str | None = None
    reason: str | None = None  # codename_match | participant_match


async def find_deal_by_address(session: AsyncSession, address: str) -> uuid.UUID | None:
    """Resolve a deal from its inbound ingest address."""
    row = (
        await session.execute(
            select(IngestAddress.deal_id).where(IngestAddress.address == address.lower())
        )
    ).first()
    return row[0] if row else None


async def upsert_participants(
    session: AsyncSession, deal_id: uuid.UUID, addresses: list[str]
) -> None:
    """Register thread participants on a deal (default policy from settings)."""
    policy = get_settings().scoping_default_policy
    existing = {
        row[0]
        for row in (
            await session.execute(
                select(DealParticipant.email_address).where(DealParticipant.deal_id == deal_id)
            )
        ).all()
    }
    for address in addresses:
        addr = address.lower()
        if not addr or addr in existing:
            continue
        existing.add(addr)
        session.add(
            DealParticipant(
                deal_id=deal_id,
                email_address=addr,
                source="thread",
                policy=policy,
            )
        )
    # Flush so a subsequent call (or the same request) sees these rows and the
    # in-memory dedup set stays consistent with the DB.
    await session.flush()


async def _participant_match(
    session: AsyncSession, addresses: list[str]
) -> tuple[uuid.UUID, str] | None:
    """Return (deal_id, policy) if any address is a known participant."""
    lowered = [a.lower() for a in addresses if a]
    if not lowered:
        return None
    row = (
        await session.execute(
            select(DealParticipant.deal_id, DealParticipant.policy).where(
                DealParticipant.email_address.in_(lowered)
            )
        )
    ).first()
    return (row[0], row[1]) if row else None


async def _codename_match(session: AsyncSession, subject: str) -> uuid.UUID | None:
    """Metadata-only classifier stand-in: a deal codename appearing in the subject.

    The gateway ``classify`` route is the seam for a real metadata classifier;
    crucially it only ever sees sender/subject/attachment metadata, never a body.
    """
    haystack = f" {subject.lower()} "
    deals = (
        (await session.execute(select(Entity).where(Entity.entity_type == "deal"))).scalars().all()
    )
    for deal in deals:
        if deal.name and f" {deal.name.lower()} " in haystack:
            return deal.id
    return None


async def route_message(session: AsyncSession, mail: ParsedMail) -> RoutingDecision:
    """Route a non-subscribed message per the strict scoping order."""
    match = await _participant_match(session, mail.participants)
    if match is not None:
        deal_id, policy = match
        if policy == "auto_ingest":
            return RoutingDecision("ingest", deal_id, "participant", "participant_match")
        return RoutingDecision("suggest", deal_id, None, "participant_match")

    codename_deal = await _codename_match(session, mail.subject)
    if codename_deal is not None:
        return RoutingDecision("suggest", codename_deal, None, "codename_match")

    return RoutingDecision("drop")


async def create_suggestion(
    session: AsyncSession,
    deal_id: uuid.UUID,
    mail: ParsedMail,
    reason: str,
    *,
    provider: str = "ingest_mailbox",
) -> ScopeSuggestion:
    """Create a scope suggestion. Preview holds sender/subject/date ONLY."""
    suggestion = ScopeSuggestion(
        deal_id=deal_id,
        provider=provider,
        item_ref=mail.message_id,
        reason=reason,
        preview={
            "sender": mail.from_addr,
            "subject": mail.subject,
            "date": mail.sent_at.isoformat() if mail.sent_at else None,
        },
        status="pending",
    )
    session.add(suggestion)
    await session.flush()
    return suggestion
