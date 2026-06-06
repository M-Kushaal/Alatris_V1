"""ConversationSubscription model: a deal's subscription to a conversation."""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class ConversationSubscription(TimestampMixin, Base):
    """Links a deal to a mailbox conversation it should ingest."""

    __tablename__ = "conversation_subscriptions"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('msgraph', 'gmail')",
            name="ck_conversation_subscriptions_provider",
        ),
        CheckConstraint(
            "subscribed_via IN ('bcc', 'forward', 'suggestion', 'manual')",
            name="ck_conversation_subscriptions_subscribed_via",
        ),
        UniqueConstraint(
            "provider",
            "mailbox",
            "conversation_ref",
            name="uq_conversation_subscriptions_provider_mailbox_ref",
        ),
    )

    deal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String, nullable=False)
    mailbox: Mapped[str] = mapped_column(String, nullable=False)
    conversation_ref: Mapped[str] = mapped_column(String, nullable=False)
    subscribed_via: Mapped[str] = mapped_column(String, nullable=False)
