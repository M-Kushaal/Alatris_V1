"""Deals router. Thin: validate -> authorize -> service."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.db import get_session
from alatris.schemas.deal import DealCreate, DealOut
from alatris.services import deal_delete
from alatris.services import deals as deal_service

router = APIRouter(
    prefix="/v1/deals",
    tags=["deals"],
    dependencies=[Depends(get_current_principal)],
)


class DealListOut(BaseModel):
    """Envelope for ``GET /v1/deals``."""

    deals: list[DealOut]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=DealOut)
async def create_deal(
    payload: DealCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> DealOut:
    """Create a new deal."""
    return await deal_service.create_deal(session, payload)


@router.get("", response_model=DealListOut)
async def list_deals(
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> DealListOut:
    """List all deals."""
    return DealListOut(deals=await deal_service.list_deals(session))


@router.get("/{deal_id}", response_model=DealOut)
async def get_deal(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> DealOut:
    """Get a single deal by id. Raises 404 problem+json if missing."""
    await require_deal_access(session, principal, deal_id)
    return await deal_service.get_deal(session, deal_id)


@router.delete("/{deal_id}")
async def delete_deal(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, object]:
    """Delete a deal and all its data; returns a counts report (audited)."""
    await require_deal_access(session, principal, deal_id)
    return await deal_delete.delete_deal(session, deal_id, actor=principal.subject)
