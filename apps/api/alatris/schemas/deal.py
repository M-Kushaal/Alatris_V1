"""Deal request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

MandateType = Literal["sell_side", "buy_side"]


class DealCreate(BaseModel):
    """Request body for ``POST /v1/deals``."""

    codename: str
    mandate_type: MandateType


class DealOut(BaseModel):
    """Response body representing a deal."""

    id: str
    codename: str
    mandate_type: MandateType
    stage: str = "sourcing"
    ingest_address: str
    item_count: int = 0
    last_activity_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
