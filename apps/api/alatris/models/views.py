"""Precomputed dashboard view tables (Phase 5 §2.1).

These are NOT computed in the request path. A debounced worker
(:mod:`alatris.views.refresh`) fully rebuilds the rows for a deal whenever an
item reaches ``ready`` or a link mutates; the dashboard endpoints only ever read
them. Each table is keyed by ``deal_id`` and wiped+rebuilt per refresh.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class ViewBuyerPipeline(TimestampMixin, Base):
    """One row per buyer on a deal: derived status + last-contact summary."""

    __tablename__ = "view_buyer_pipeline"
    __table_args__ = (
        CheckConstraint(
            "status IN ('approached', 'nda_signed', 'cim_sent', 'ioi_received', "
            "'term_sheet_received', 'declined')",
            name="ck_view_buyer_pipeline_status",
        ),
        Index("ix_view_buyer_pipeline_deal_id", "deal_id"),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    buyer_entity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=True
    )
    buyer_name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    silent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    silent_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latest_item_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    latest_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    items_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ViewTermsheetMatrix(TimestampMixin, Base):
    """One row per term-sheet item: extracted fields + low-confidence flags."""

    __tablename__ = "view_termsheet_matrix"
    __table_args__ = (Index("ix_view_termsheet_matrix_deal_id", "deal_id"),)

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    buyer_name: Mapped[str | None] = mapped_column(String, nullable=True)
    # {field: value} for every extracted term-sheet field.
    fields: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    # {field: source_quote} so each cell can link to its passage.
    sources: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    # Field keys whose extraction confidence was < 0.8 (rendered with a flag).
    flagged_fields: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    item_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ViewTimeline(TimestampMixin, Base):
    """One row per deal item, ordered chronologically for the timeline view."""

    __tablename__ = "view_timeline"
    __table_args__ = (
        Index("ix_view_timeline_deal_id", "deal_id"),
        Index("ix_view_timeline_deal_ts", "deal_id", "item_ts"),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    item_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    item_type: Mapped[str] = mapped_column(String, nullable=False)
    sub_type: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    buyer_entity_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
