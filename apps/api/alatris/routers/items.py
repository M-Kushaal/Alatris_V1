"""Items router: manual upload, the database-view feed, detail, reclassify, raw."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.config import get_settings
from alatris.core.db import get_session
from alatris.core.storage import get_object_store
from alatris.schemas.item import ItemListOut, ItemOut, ItemReclassify
from alatris.services import items as item_service

router = APIRouter(prefix="/v1", tags=["items"])


@router.post(
    "/deals/{deal_id}/items",
    status_code=status.HTTP_201_CREATED,
    response_model=ItemListOut,
)
async def upload_items(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    files: Annotated[list[UploadFile], File(description="One or more files to ingest")],
) -> ItemListOut:
    """Upload one or more files to a deal. Returns provisional items immediately.

    In ``inline`` ingest mode the pipeline runs in this request; in ``worker``
    mode each item is enqueued for the Celery worker and returned as ``processing``.
    """
    await require_deal_access(deal_id)
    uploads = [
        item_service.UploadedFile(
            filename=f.filename or "upload",
            content_type=f.content_type,
            data=await f.read(),
        )
        for f in files
    ]
    items = await item_service.create_items(session, deal_id, uploads)

    settings = get_settings()
    if settings.ingest_mode == "inline":
        from alatris.pipeline.runner import run_item_pipeline

        for item in items:
            await run_item_pipeline(session, str(item.id))
    else:
        # Persist provisional rows before the worker can pick them up.
        await session.commit()
        from alatris.workers.tasks.process_item import process_item

        for item in items:
            process_item.delay(str(item.id))

    return ItemListOut(items=[item_service.item_to_out(item, deal_id=deal_id) for item in items])


@router.get("/deals/{deal_id}/items", response_model=ItemListOut)
async def list_deal_items(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
    item_type: Annotated[str | None, Query()] = None,
    sub_type: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
) -> ItemListOut:
    """The database-view feed: items linked to the deal, filterable."""
    await require_deal_access(deal_id)
    items = await item_service.list_items(
        session, deal_id, item_type=item_type, sub_type=sub_type, q=q
    )
    return ItemListOut(items=[item_service.item_to_out(item, deal_id=deal_id) for item in items])


@router.get("/items/{item_id}", response_model=ItemOut)
async def get_item(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ItemOut:
    """Item detail with classification, extracted fields, and chunk count."""
    item = await item_service.get_item(session, item_id)
    deal_id = await item_service.get_item_deal_id(session, item.id)
    return item_service.item_to_out(item, deal_id=deal_id)


@router.patch("/items/{item_id}", response_model=ItemOut)
async def reclassify_item(
    item_id: str,
    payload: ItemReclassify,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ItemOut:
    """Manually reclassify an item (type, sub-type, and/or data layer)."""
    item = await item_service.reclassify_item(session, item_id, payload)
    deal_id = await item_service.get_item_deal_id(session, item.id)
    return item_service.item_to_out(item, deal_id=deal_id)


@router.get("/items/{item_id}/raw")
async def get_item_raw(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> Response:
    """Stream the raw uploaded bytes for an item (source viewer / download)."""
    item = await item_service.get_item(session, item_id)
    metadata = item.item_metadata or {}
    if not item.file_path:
        from alatris.core.problems import ProblemException

        raise ProblemException(
            status=404, title="Raw file not found", detail="This item has no stored file."
        )
    data = get_object_store().get(item.file_path)
    media_type = metadata.get("content_type") or "application/octet-stream"
    filename = metadata.get("file_name") or "download"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
