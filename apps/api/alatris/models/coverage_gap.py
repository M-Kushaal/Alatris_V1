"""CoverageGap model: a known gap in a deal's captured record (Phase 4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class CoverageGap(TimestampMixin, Base):
    """A detected gap (e.g. a meeting with no transcript) surfaced in answers."""

    __tablename__ = "coverage_gaps"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('meeting_no_transcript', 'thread_silent')",
            name="ck_coverage_gaps_kind",
        ),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    ref: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
