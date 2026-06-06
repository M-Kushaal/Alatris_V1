"""Item model: an ingested unit of content (email/document/transcript)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class Item(TimestampMixin, Base):
    """A unit of ingested content."""

    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint(
            "item_type IN ('email', 'document', 'transcript')",
            name="ck_items_item_type",
        ),
        CheckConstraint(
            "sub_type IS NULL OR sub_type IN "
            "('term_sheet', 'cim', 'teaser', 'nda', 'ioi', 'loi', 'model', 'research')",
            name="ck_items_sub_type",
        ),
        CheckConstraint(
            "data_layer IN ('primary', 'secondary')",
            name="ck_items_data_layer",
        ),
        CheckConstraint(
            "status IN ('processing', 'ready', 'failed')",
            name="ck_items_status",
        ),
        UniqueConstraint("source", "source_ref", name="uq_items_source_source_ref"),
    )

    item_type: Mapped[str] = mapped_column(String, nullable=False)
    sub_type: Mapped[str | None] = mapped_column(String, nullable=True)
    data_layer: Mapped[str] = mapped_column(String, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    source_ref: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str | None] = mapped_column(String, nullable=True)
    content_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="processing")
    # 'metadata' is reserved on Declarative, so map the column under a different
    # python attribute name. Holds unresolved_refs and other per-item data.
    item_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, nullable=False, default=dict
    )
    item_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
