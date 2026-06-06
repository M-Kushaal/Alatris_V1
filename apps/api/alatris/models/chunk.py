"""Chunk model: a text chunk of an item.

Embeddings live in Qdrant keyed by ``chunks.id``; there is no vector column.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class Chunk(TimestampMixin, Base):
    """A contiguous text chunk derived from an item."""

    __tablename__ = "chunks"

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(String, nullable=True)
