"""DealParticipant model: a participant (by email) associated with a deal."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class DealParticipant(TimestampMixin, Base):
    """A participant on a deal, optionally linked to a resolved entity."""

    __tablename__ = "deal_participants"
    __table_args__ = (
        CheckConstraint(
            "source IN ('thread', 'manual')",
            name="ck_deal_participants_source",
        ),
        CheckConstraint(
            "policy IN ('auto_ingest', 'suggest')",
            name="ck_deal_participants_policy",
        ),
        UniqueConstraint("deal_id", "email_address", name="uq_deal_participants_deal_email"),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=True
    )
    email_address: Mapped[str] = mapped_column(String, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    policy: Mapped[str] = mapped_column(String, nullable=False, default="suggest")
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
