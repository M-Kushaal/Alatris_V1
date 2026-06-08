"""Phase 5 schemas: buyer pipeline, term-sheet matrix, timeline dashboards."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class BuyerPipelineRow(BaseModel):
    buyer_entity_id: str | None
    buyer_name: str
    status: str
    silent: bool
    silent_days: int
    last_contact_at: datetime | None
    latest_item_id: str | None
    latest_snippet: str | None
    items_count: int


class PipelineOut(BaseModel):
    rows: list[BuyerPipelineRow]
    counts_by_status: dict[str, int]


class TermsheetRow(BaseModel):
    item_id: str
    buyer_name: str | None
    fields: dict[str, Any]
    sources: dict[str, Any]
    flagged_fields: list[str]
    item_ts: datetime | None


class TermsheetMatrixOut(BaseModel):
    # Canonical field order for the matrix rows (field key + display label).
    columns: list[dict[str, str]]
    rows: list[TermsheetRow]


class TimelineRow(BaseModel):
    item_id: str
    item_ts: datetime | None
    item_type: str
    sub_type: str | None
    title: str | None
    buyer_entity_id: str | None
    snippet: str | None
    is_gap: bool = False


class TimelineOut(BaseModel):
    rows: list[TimelineRow]
    next_cursor: str | None
