"""Item request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

ItemType = Literal["email", "document", "transcript"]
SubType = Literal["term_sheet", "cim", "teaser", "nda", "ioi", "loi", "model", "research"]
DataLayer = Literal["primary", "secondary"]
ItemStatus = Literal["processing", "ready", "failed"]


class ItemParty(BaseModel):
    """A resolved entity linked to an item (party chip in the database view)."""

    id: str
    name: str
    entity_type: str
    link_type: str


class ItemOut(BaseModel):
    """Response body representing an ingested item."""

    id: str
    deal_id: str | None = None
    item_type: ItemType
    sub_type: SubType | None = None
    data_layer: DataLayer
    source: str
    source_ref: str | None = None
    file_name: str | None = None
    status: ItemStatus
    chunk_count: int = 0
    extracted_fields: dict[str, Any] = {}
    # Rich term-sheet extraction: {field: {value, source_quote, confidence, flagged}}.
    termsheet: dict[str, Any] = {}
    classification_uncertain: bool = False
    pipeline_stage: str | None = None
    failure: dict[str, Any] | None = None
    parties: list[ItemParty] = []
    created_at: datetime
    updated_at: datetime
    item_ts: datetime | None = None


class ItemListOut(BaseModel):
    """Envelope for item-list endpoints."""

    items: list[ItemOut]
    next_cursor: str | None = None


class ItemContentChunk(BaseModel):
    """One chunk of an item's processed text (for the in-document overview)."""

    id: str
    chunk_index: int
    section_path: str | None = None
    text: str


class ItemContentOut(BaseModel):
    """An item's processed content for the browsable overview + in-doc search.

    ``content_text`` is the full extracted text (tab-delimited for spreadsheets);
    ``chunks`` are the post-chunking segments with their heading trail.
    """

    id: str
    item_type: ItemType
    sub_type: SubType | None = None
    file_name: str | None = None
    content_text: str
    chunks: list[ItemContentChunk]


class ItemReclassify(BaseModel):
    """Request body for ``PATCH /v1/items/{id}`` (manual reclassification).

    All fields optional; only those provided are changed.
    """

    item_type: ItemType | None = None
    sub_type: SubType | None = None
    data_layer: DataLayer | None = None
