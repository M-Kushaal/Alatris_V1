"""Phase 4 router: the scope (compliance) screen, sync status, adoption metrics.

Every scope mutation here writes an audit row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.models.audit_log import AuditLog
from alatris.models.connection import Connection
from alatris.models.participant import DealParticipant
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.sync_state import SyncState
from alatris.schemas.scope import (
    AdoptionOut,
    AuditOut,
    ConnectionStatusOut,
    ParticipantOut,
    ParticipantPolicyUpdate,
    ScopeScreenOut,
    ScopeSuggestionOut,
    SubscriptionOut,
    SyncStatusOut,
)
from alatris.services.audit import write_audit

router = APIRouter(prefix="/v1", tags=["scope"], dependencies=[Depends(get_current_principal)])

_STALE_AFTER = timedelta(minutes=30)


@router.get("/deals/{deal_id}/scope", response_model=ScopeScreenOut)
async def get_scope_screen(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> ScopeScreenOut:
    """The compliance screen: subscriptions, participants, suggestions, audit."""
    await require_deal_access(session, principal, deal_id)
    parsed = uuid.UUID(deal_id)

    subs = (
        (
            await session.execute(
                select(ConversationSubscription).where(ConversationSubscription.deal_id == parsed)
            )
        )
        .scalars()
        .all()
    )
    parts = (
        (await session.execute(select(DealParticipant).where(DealParticipant.deal_id == parsed)))
        .scalars()
        .all()
    )
    suggestions = (
        (
            await session.execute(
                select(ScopeSuggestion).where(
                    ScopeSuggestion.deal_id == parsed, ScopeSuggestion.status == "pending"
                )
            )
        )
        .scalars()
        .all()
    )
    audit = (
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.target_id == deal_id)
                .order_by(AuditLog.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )

    return ScopeScreenOut(
        subscriptions=[
            SubscriptionOut(
                id=str(s.id),
                provider=s.provider,
                mailbox=s.mailbox,
                conversation_ref=s.conversation_ref,
                subscribed_via=s.subscribed_via,
                created_at=s.created_at,
            )
            for s in subs
        ],
        participants=[
            ParticipantOut(
                id=str(p.id),
                email_address=p.email_address,
                policy=p.policy,
                source=p.source,
                entity_id=str(p.entity_id) if p.entity_id else None,
            )
            for p in parts
        ],
        suggestions=[
            ScopeSuggestionOut(
                id=str(s.id),
                provider=s.provider,
                reason=s.reason,
                preview=s.preview,
                status=s.status,
                created_at=s.created_at,
            )
            for s in suggestions
        ],
        audit=[
            AuditOut(
                id=str(a.id),
                actor=a.actor,
                action=a.action,
                target_type=a.target_type,
                target_id=a.target_id,
                detail=a.detail,
                created_at=a.created_at,
            )
            for a in audit
        ],
    )


@router.patch("/participants/{participant_id}", response_model=ParticipantOut)
async def update_participant_policy(
    participant_id: str,
    payload: ParticipantPolicyUpdate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ParticipantOut:
    """Toggle a participant's scope policy (auto_ingest / suggest)."""
    participant = await session.get(DealParticipant, uuid.UUID(participant_id))
    if participant is None:
        raise ProblemException(status=404, title="Not found", detail="No such participant.")
    participant.policy = payload.policy
    await write_audit(
        session,
        actor="user",
        action="participant_policy_changed",
        target_type="deal",
        target_id=str(participant.deal_id),
        detail={"participant": participant.email_address, "policy": payload.policy},
    )
    await session.flush()
    return ParticipantOut(
        id=str(participant.id),
        email_address=participant.email_address,
        policy=participant.policy,
        source=participant.source,
        entity_id=str(participant.entity_id) if participant.entity_id else None,
    )


@router.post("/scope-suggestions/{suggestion_id}/accept")
async def accept_scope_suggestion(
    suggestion_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, str]:
    """Accept a suggestion: subscribe the conversation and audit.

    The thread fetch + ingest runs on the provider connector (deferred until a
    live connection exists); here we record the subscription and decision.
    """
    suggestion = await session.get(ScopeSuggestion, uuid.UUID(suggestion_id))
    if suggestion is None:
        raise ProblemException(status=404, title="Not found", detail="No such suggestion.")
    suggestion.status = "accepted"
    session.add(
        ConversationSubscription(
            deal_id=suggestion.deal_id,
            provider="msgraph" if suggestion.provider == "msgraph" else "gmail",
            mailbox="",
            conversation_ref=suggestion.item_ref,
            subscribed_via="suggestion",
        )
    )
    await write_audit(
        session,
        actor="user",
        action="suggestion_accepted",
        target_type="deal",
        target_id=str(suggestion.deal_id),
        detail={"suggestion": suggestion_id, "reason": suggestion.reason},
    )
    await session.flush()
    return {"status": "accepted"}


@router.post("/scope-suggestions/{suggestion_id}/reject")
async def reject_scope_suggestion(
    suggestion_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, str]:
    """Reject a suggestion (remembered, never re-suggested); audited."""
    suggestion = await session.get(ScopeSuggestion, uuid.UUID(suggestion_id))
    if suggestion is None:
        raise ProblemException(status=404, title="Not found", detail="No such suggestion.")
    suggestion.status = "rejected"
    await write_audit(
        session,
        actor="user",
        action="suggestion_rejected",
        target_type="deal",
        target_id=str(suggestion.deal_id),
        detail={"suggestion": suggestion_id},
    )
    await session.flush()
    return {"status": "rejected"}


@router.get("/sync/status", response_model=SyncStatusOut)
async def sync_status(
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> SyncStatusOut:
    """Per-connection sync health (last sync, staleness)."""
    connections = (await session.execute(select(Connection))).scalars().all()
    out: list[ConnectionStatusOut] = []
    now = datetime.now(UTC)
    for conn in connections:
        last = (
            await session.execute(
                select(func.max(SyncState.last_synced_at)).where(
                    SyncState.mailbox == conn.account_email
                )
            )
        ).scalar_one_or_none()
        # SQLite (and naive Postgres rows) drop tzinfo; assume UTC before comparing.
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        stale = last is None or (now - last) > _STALE_AFTER
        out.append(
            ConnectionStatusOut(
                provider=conn.provider,
                account_email=conn.account_email,
                status=conn.status,
                last_synced_at=last,
                stale=stale and conn.status == "active",
            )
        )
    return SyncStatusOut(connections=out)


@router.get("/metrics/adoption", response_model=AdoptionOut)
async def adoption_metrics(
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    deal_id: Annotated[str | None, Query()] = None,
) -> AdoptionOut:
    """Live adoption snapshot: subscription count + suggestion accept rate.

    (The nightly ``metrics_daily`` rollup is deferred; this computes live.)
    """
    sub_count = int(
        (
            await session.execute(select(func.count()).select_from(ConversationSubscription))
        ).scalar_one()
    )
    accepted = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ScopeSuggestion)
                .where(ScopeSuggestion.status == "accepted")
            )
        ).scalar_one()
    )
    decided = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ScopeSuggestion)
                .where(ScopeSuggestion.status.in_(("accepted", "rejected")))
            )
        ).scalar_one()
    )
    total = int(
        (await session.execute(select(func.count()).select_from(ScopeSuggestion))).scalar_one()
    )
    rate = (accepted / decided) if decided else 0.0
    return AdoptionOut(
        subscriptions=sub_count, suggestions_total=total, suggestion_accept_rate=rate
    )
