"""QueryLog model: one row per deal query (timings + validation, no answer text)."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class QueryLog(TimestampMixin, Base):
    """Audit/eval signal for a query. The answer text is never stored (privacy)."""

    __tablename__ = "query_log"

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retrieval_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uncited_claims: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_citations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
