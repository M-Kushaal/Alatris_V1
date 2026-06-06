"""ScopeSuggestion model: a suggested item to scope into a deal."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class ScopeSuggestion(TimestampMixin, Base):
    """A suggestion to associate an external item with a deal."""

    __tablename__ = "scope_suggestions"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('codename_match', 'participant_match', 'attachment_shape')",
            name="ck_scope_suggestions_reason",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_scope_suggestions_status",
        ),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String, nullable=False)
    item_ref: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    # Preview holds sender/subject/date ONLY (no body content).
    preview: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
