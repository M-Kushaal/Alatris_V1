"""MergeSuggestion model: a proposed (never automatic) entity merge (Phase 3)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class MergeSuggestion(TimestampMixin, Base):
    """A suggestion that two entities are the same. Humans accept/reject; the
    system never auto-merges (Phase 3 hard rule)."""

    __tablename__ = "merge_suggestions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_merge_suggestions_status",
        ),
        UniqueConstraint("entity_a", "entity_b", name="uq_merge_suggestions_pair"),
    )

    entity_a: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    entity_b: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
