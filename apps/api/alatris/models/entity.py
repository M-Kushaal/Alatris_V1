"""Entity model: a person, company, or deal."""

from __future__ import annotations

from typing import Any

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class Entity(TimestampMixin, Base):
    """A resolved or provisional entity. A 'deal' is an entity of this kind."""

    __tablename__ = "entities"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('person', 'company', 'deal')",
            name="ck_entities_entity_type",
        ),
        CheckConstraint(
            "status IN ('confirmed', 'provisional')",
            name="ck_entities_status",
        ),
    )

    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="provisional")
    # 'metadata' is reserved on Declarative; map the column under another name.
    entity_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, nullable=False, default=dict
    )
