"""SyncState model: cursor/state for incremental provider syncs."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class SyncState(TimestampMixin, Base):
    """Tracks the sync cursor for a provider resource."""

    __tablename__ = "sync_state"

    provider: Mapped[str] = mapped_column(String, nullable=False)
    mailbox: Mapped[str | None] = mapped_column(String, nullable=True)
    resource: Mapped[str] = mapped_column(String, nullable=False)
    cursor: Mapped[str | None] = mapped_column(String, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
