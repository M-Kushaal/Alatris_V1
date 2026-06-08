"""IngestAddress model: a deal's unique inbound BCC address (Phase 4)."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class IngestAddress(TimestampMixin, Base):
    """Maps a unique inbound address to the deal it scopes mail into."""

    __tablename__ = "ingest_addresses"
    __table_args__ = (UniqueConstraint("address", name="uq_ingest_addresses_address"),)

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    address: Mapped[str] = mapped_column(String, nullable=False)
