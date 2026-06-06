"""ItemEntityLink model: an edge between an item and an entity."""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class ItemEntityLink(TimestampMixin, Base):
    """A typed, scored link between an item and an entity."""

    __tablename__ = "item_entity_links"
    __table_args__ = (
        CheckConstraint(
            "review_status IN ('auto', 'pending_review', 'confirmed', 'rejected')",
            name="ck_item_entity_links_review_status",
        ),
        UniqueConstraint("item_id", "entity_id", "link_type", name="uq_item_entity_links_triplet"),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    # Intended values: sent_by | sent_to | mentions | belongs_to_deal | research_for | ...
    link_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_status: Mapped[str] = mapped_column(String, nullable=False, default="auto")
