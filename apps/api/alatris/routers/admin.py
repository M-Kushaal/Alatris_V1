"""Admin router: operational visibility into model spend (Workstream E)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from alatris.core.auth import get_current_principal
from alatris.core.spend import get_spend_tracker

router = APIRouter(
    prefix="/v1/admin",
    tags=["admin"],
    dependencies=[Depends(get_current_principal)],
)


@router.get("/spend")
async def spend_summary() -> dict[str, Any]:
    """Today's estimated spend, the daily ceiling, and per-route call counts."""
    return get_spend_tracker().snapshot()
