"""Phase 3 schemas: entities, review queue, and merge suggestions."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class EntitySummary(BaseModel):
    """Compact entity reference for chips and side-by-side cards."""

    id: str
    name: str
    entity_type: str
    status: str


class EntityOut(BaseModel):
    """Full entity profile."""

    id: str
    name: str
    entity_type: str
    status: str
    metadata: dict[str, Any] = {}
    aliases: list[str] = []


class ReviewLinkOut(BaseModel):
    """A pending link awaiting human confirmation."""

    link_id: str
    item_id: str
    item_title: str | None
    item_snippet: str
    link_type: str
    confidence: float
    quote_context: str | None
    entity: EntitySummary


class ReviewQueueOut(BaseModel):
    links: list[ReviewLinkOut]


class MergeSuggestionOut(BaseModel):
    id: str
    score: float
    status: str
    evidence: dict[str, Any]
    entity_a: EntitySummary
    entity_b: EntitySummary


class MergeSuggestionListOut(BaseModel):
    suggestions: list[MergeSuggestionOut]
