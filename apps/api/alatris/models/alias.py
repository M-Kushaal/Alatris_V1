"""EntityAlias model: an alternate name/identifier for an entity."""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class EntityAlias(TimestampMixin, Base):
    """An alias (name, email, domain, informal) for an entity."""

    __tablename__ = "entity_aliases"
    __table_args__ = (
        CheckConstraint(
            "alias_type IN ('formal_name', 'email_address', 'email_domain', 'informal')",
            name="ck_entity_aliases_alias_type",
        ),
        # Functional index on lower(alias_text). Portable across Postgres and
        # SQLite, so it lives in model metadata (unlike the GIN index, which is
        # Postgres-only and declared in the migration).
        Index("ix_entity_aliases_lower_alias_text", func.lower(text("alias_text"))),
    )

    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    alias_text: Mapped[str] = mapped_column(String, nullable=False)
    alias_type: Mapped[str] = mapped_column(String, nullable=False)
