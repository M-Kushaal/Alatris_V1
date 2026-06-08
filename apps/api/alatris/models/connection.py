"""Connection model: an OAuth-connected mailbox/drive account (Phase 4)."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class Connection(TimestampMixin, Base):
    """A connected provider account. Tokens are stored Fernet-encrypted."""

    __tablename__ = "connections"
    __table_args__ = (
        CheckConstraint("provider IN ('msgraph', 'google')", name="ck_connections_provider"),
        CheckConstraint("status IN ('active', 'expired', 'revoked')", name="ck_connections_status"),
    )

    provider: Mapped[str] = mapped_column(String, nullable=False)
    account_email: Mapped[str] = mapped_column(String, nullable=False)
    # Fernet ciphertext (never plaintext). NULL only before first token exchange.
    encrypted_tokens: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    scopes: Mapped[str] = mapped_column(String, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
