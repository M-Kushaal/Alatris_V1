"""Phase 3 router: review queue, link confirm/reject, merge suggestions, entities."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from alatris.core.auth import Principal, get_current_principal
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.core.vectors import VectorPoint, get_ref_vector_store
from alatris.intelligence import merge as merge_service
from alatris.intelligence.extract_refs import Reference
from alatris.intelligence.resolve import _add_alias, _ref_payload
from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.merge_suggestion import MergeSuggestion
from alatris.pipeline.embed import embed_text
from alatris.schemas.entity import (
    EntityOut,
    EntitySummary,
    MergeSuggestionListOut,
    MergeSuggestionOut,
    ReviewLinkOut,
    ReviewQueueOut,
)
from alatris.schemas.item import ItemListOut
from alatris.services import items as item_service
from alatris.workers.tasks.backward_scan import trigger_backward_scan

router = APIRouter(
    prefix="/v1", tags=["intelligence"], dependencies=[Depends(get_current_principal)]
)

DEAL_LINK_TYPE = "belongs_to_deal"


def _summary(entity: Entity) -> EntitySummary:
    return EntitySummary(
        id=str(entity.id),
        name=entity.name,
        entity_type=entity.entity_type,
        status=entity.status,
    )


def _quote_for(metadata: dict[str, Any], entity_id: str) -> str | None:
    for ref in metadata.get("unresolved_refs", []):
        if ref.get("resolved_entity_id") == entity_id:
            quote: str | None = ref.get("quote_context")
            return quote
    return None


def _stored_ref(metadata: dict[str, Any], entity_id: str) -> dict[str, Any] | None:
    for ref in metadata.get("unresolved_refs", []):
        if ref.get("resolved_entity_id") == entity_id:
            stored: dict[str, Any] = ref
            return stored
    return None


async def _get_link(session: AsyncSession, link_id: str) -> ItemEntityLink:
    try:
        parsed = uuid.UUID(link_id)
    except ValueError:
        raise ProblemException(status=404, title="Link not found", detail="Invalid id.") from None
    link = await session.get(ItemEntityLink, parsed)
    if link is None:
        raise ProblemException(status=404, title="Link not found", detail="No such link.")
    return link


@router.get("/review-queue", response_model=ReviewQueueOut)
async def review_queue(
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    deal_id: Annotated[str | None, Query()] = None,
) -> ReviewQueueOut:
    """Pending links awaiting confirmation, with context and the candidate entity."""
    stmt = select(ItemEntityLink).where(ItemEntityLink.review_status == "pending_review")
    if deal_id is not None:
        deal_link = aliased(ItemEntityLink)
        stmt = stmt.join(deal_link, deal_link.item_id == ItemEntityLink.item_id).where(
            deal_link.entity_id == uuid.UUID(deal_id),
            deal_link.link_type == DEAL_LINK_TYPE,
        )
    links = (await session.execute(stmt)).scalars().all()

    out: list[ReviewLinkOut] = []
    for link in links:
        item = await session.get(Item, link.item_id)
        entity = await session.get(Entity, link.entity_id)
        if item is None or entity is None:
            continue
        metadata = item.item_metadata or {}
        out.append(
            ReviewLinkOut(
                link_id=str(link.id),
                item_id=str(item.id),
                item_title=metadata.get("file_name"),
                item_snippet=(item.content_text or "")[:240],
                link_type=link.link_type,
                confidence=link.confidence,
                quote_context=_quote_for(metadata, str(entity.id)),
                entity=_summary(entity),
            )
        )
    return ReviewQueueOut(links=out)


@router.post("/links/{link_id}/confirm", response_model=ReviewLinkOut)
async def confirm_link(
    link_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ReviewLinkOut:
    """Confirm a pending link: mark confirmed, learn aliases, trigger backward scan."""
    link = await _get_link(session, link_id)
    link.review_status = "confirmed"

    item = await session.get(Item, link.item_id)
    entity = await session.get(Entity, link.entity_id)
    if item is None or entity is None:  # pragma: no cover - FK guarantees presence
        raise ProblemException(status=404, title="Not found", detail="Item or entity missing.")

    metadata = item.item_metadata or {}
    ref = _stored_ref(metadata, str(entity.id))
    if ref:
        if ref.get("inferred_name"):
            await _add_alias(session, entity.id, ref["inferred_name"], "informal")
        email = (ref.get("attributes") or {}).get("email")
        if email:
            await _add_alias(session, entity.id, email, "email_address")
    await session.flush()
    await trigger_backward_scan(session, str(entity.id))

    return ReviewLinkOut(
        link_id=str(link.id),
        item_id=str(item.id),
        item_title=metadata.get("file_name"),
        item_snippet=(item.content_text or "")[:240],
        link_type=link.link_type,
        confidence=link.confidence,
        quote_context=_quote_for(metadata, str(entity.id)),
        entity=_summary(entity),
    )


@router.post("/links/{link_id}/reject")
async def reject_link(
    link_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, str]:
    """Reject a pending link: mark rejected and return the reference to unresolved."""
    link = await _get_link(session, link_id)
    link.review_status = "rejected"

    item = await session.get(Item, link.item_id)
    if item is not None:
        metadata = dict(item.item_metadata or {})
        ref = _stored_ref(metadata, str(link.entity_id))
        if ref is not None:
            ref["resolved_entity_id"] = None
            item.item_metadata = metadata
            # Make the reference searchable again for future backward scans.
            reference = Reference(
                ref_index=int(ref["ref_index"]),
                raw_text=ref.get("raw_text", ""),
                inferred_name=ref.get("inferred_name", ""),
                entity_type=ref.get("entity_type", "person"),
                relationship=ref.get("relationship", "mentions"),
                attributes=ref.get("attributes", {}),
                quote_context=ref.get("quote_context", ""),
            )
            get_ref_vector_store().upsert(
                [
                    VectorPoint(
                        id=f"{item.id}:{reference.ref_index}",
                        vector=embed_text(reference.embed_text()),
                        payload=_ref_payload(reference, item.id, []),
                    )
                ]
            )
    await session.flush()
    return {"status": "rejected"}


@router.get("/merge-suggestions", response_model=MergeSuggestionListOut)
async def list_merge_suggestions(
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    status: Annotated[str, Query()] = "pending",
) -> MergeSuggestionListOut:
    """Pending (or filtered) entity-merge suggestions with both profiles."""
    rows = (
        (await session.execute(select(MergeSuggestion).where(MergeSuggestion.status == status)))
        .scalars()
        .all()
    )
    out: list[MergeSuggestionOut] = []
    for suggestion in rows:
        a = await session.get(Entity, suggestion.entity_a)
        b = await session.get(Entity, suggestion.entity_b)
        if a is None or b is None:
            continue
        out.append(
            MergeSuggestionOut(
                id=str(suggestion.id),
                score=suggestion.score,
                status=suggestion.status,
                evidence=suggestion.evidence,
                entity_a=_summary(a),
                entity_b=_summary(b),
            )
        )
    return MergeSuggestionListOut(suggestions=out)


@router.post("/merge-suggestions/{suggestion_id}/accept", response_model=EntitySummary)
async def accept_merge_suggestion(
    suggestion_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> EntitySummary:
    """Accept a merge: repoint everything to the winner and delete the loser."""
    try:
        winner = await merge_service.accept_merge(session, uuid.UUID(suggestion_id))
    except ValueError as exc:
        raise ProblemException(status=404, title="Merge failed", detail=str(exc)) from None
    return _summary(winner)


@router.post("/merge-suggestions/{suggestion_id}/reject")
async def reject_merge_suggestion(
    suggestion_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, str]:
    """Reject a merge suggestion (the pair is remembered, never re-suggested)."""
    try:
        await merge_service.reject_merge(session, uuid.UUID(suggestion_id))
    except ValueError as exc:
        raise ProblemException(status=404, title="Merge not found", detail=str(exc)) from None
    return {"status": "rejected"}


@router.get("/entities/{entity_id}", response_model=EntityOut)
async def get_entity(
    entity_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> EntityOut:
    """Entity profile with its aliases."""
    try:
        parsed = uuid.UUID(entity_id)
    except ValueError:
        raise ProblemException(status=404, title="Entity not found", detail="Invalid id.") from None
    entity = await session.get(Entity, parsed)
    if entity is None:
        raise ProblemException(status=404, title="Entity not found", detail="No such entity.")
    aliases = (
        (
            await session.execute(
                select(EntityAlias.alias_text).where(EntityAlias.entity_id == parsed)
            )
        )
        .scalars()
        .all()
    )
    return EntityOut(
        id=str(entity.id),
        name=entity.name,
        entity_type=entity.entity_type,
        status=entity.status,
        metadata=entity.entity_metadata or {},
        aliases=list(aliases),
    )


@router.get("/entities/{entity_id}/items", response_model=ItemListOut)
async def get_entity_items(
    entity_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> ItemListOut:
    """All items linked to an entity (any link type), most recent first."""
    try:
        parsed = uuid.UUID(entity_id)
    except ValueError:
        raise ProblemException(status=404, title="Entity not found", detail="Invalid id.") from None

    offset = int(cursor) if cursor and cursor.isdigit() else 0
    stmt = (
        select(Item)
        .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
        .where(
            ItemEntityLink.entity_id == parsed,
            ItemEntityLink.review_status != "rejected",
            ItemEntityLink.link_type != DEAL_LINK_TYPE,
        )
        .order_by(Item.item_ts.desc().nullslast(), Item.created_at.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = str(offset + limit) if has_more else None
    return ItemListOut(
        items=[item_service.item_to_out(item) for item in items],
        next_cursor=next_cursor,
    )
