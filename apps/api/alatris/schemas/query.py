"""Query request schema for the deal Q&A endpoint."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from alatris.schemas.item import DataLayer, ItemType, SubType


class QueryRequest(BaseModel):
    """Request body for ``POST /v1/deals/{id}/query``.

    The answer streams back as Server-Sent Events:
    - ``token``    — ``{"text": str}``: incremental answer text.
    - ``citation`` — ``{"chunk_id", "item_id", "label", "data_layer", "snippet"}``.
    - ``done``     — ``{}``: end of stream.
    """

    question: str = Field(min_length=1)
    # Optional structured filters applied to the hybrid retrieval.
    item_type: ItemType | None = None
    sub_type: SubType | None = None
    data_layer: DataLayer | None = None
    # Optional entity scope: restrict retrieval to items linked to this entity.
    entity_id: str | None = None


class ChunkOut(BaseModel):
    """Chunk detail powering the citation panel (Phase 2 §2.6)."""

    id: str
    item_id: str
    item_title: str | None
    item_ts: datetime | None
    data_layer: DataLayer
    section_path: str | None
    text: str
    file_url: str
    prev_chunk_id: str | None
    next_chunk_id: str | None
