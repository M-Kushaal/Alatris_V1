"""Phase 4 schemas: scope screen, sync status, adoption metrics."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class SubscriptionOut(BaseModel):
    id: str
    provider: str
    mailbox: str
    conversation_ref: str
    subscribed_via: str
    created_at: datetime


class ParticipantOut(BaseModel):
    id: str
    email_address: str
    policy: str
    source: str
    entity_id: str | None


class ParticipantPolicyUpdate(BaseModel):
    policy: Literal["auto_ingest", "suggest"]


class ScopeSuggestionOut(BaseModel):
    id: str
    provider: str
    reason: str
    preview: dict[str, Any]
    status: str
    created_at: datetime


class AuditOut(BaseModel):
    id: str
    actor: str
    action: str
    target_type: str
    target_id: str | None
    detail: dict[str, Any]
    created_at: datetime


class ScopeScreenOut(BaseModel):
    subscriptions: list[SubscriptionOut]
    participants: list[ParticipantOut]
    suggestions: list[ScopeSuggestionOut]
    audit: list[AuditOut]


class ConnectionStatusOut(BaseModel):
    provider: str
    account_email: str
    status: str
    last_synced_at: datetime | None
    stale: bool


class SyncStatusOut(BaseModel):
    connections: list[ConnectionStatusOut]


class AdoptionOut(BaseModel):
    subscriptions: int
    suggestions_total: int
    suggestion_accept_rate: float
