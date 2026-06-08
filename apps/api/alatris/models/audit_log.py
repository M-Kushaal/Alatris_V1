"""AuditLog model: append-only record of scope/security mutations (Phase 4)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, JSONType, TimestampMixin


class AuditLog(TimestampMixin, Base):
    """Append-only audit entry. Never UPDATEd or DELETEd in application code."""

    __tablename__ = "audit_log"

    actor: Mapped[str] = mapped_column(String, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    target_type: Mapped[str] = mapped_column(String, nullable=False)
    target_id: Mapped[str | None] = mapped_column(String, nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
