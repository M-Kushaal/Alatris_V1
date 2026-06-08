"""Items router: manual upload, the database-view feed, detail, reclassify, raw."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.config import get_settings
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.core.storage import get_object_store
from alatris.schemas.item import (
    ItemContentChunk,
    ItemContentOut,
    ItemListOut,
    ItemOut,
    ItemReclassify,
)
from alatris.services import items as item_service

router = APIRouter(prefix="/v1", tags=["items"], dependencies=[Depends(get_current_principal)])


@router.post(
    "/deals/{deal_id}/items",
    status_code=status.HTTP_201_CREATED,
    response_model=ItemListOut,
)
async def upload_items(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
    files: Annotated[list[UploadFile], File(description="One or more files to ingest")],
) -> ItemListOut:
    """Upload one or more files to a deal. Returns provisional items immediately.

    In ``inline`` ingest mode the pipeline runs in this request; in ``worker``
    mode each item is enqueued for the Celery worker and returned as ``processing``.
    """
    await require_deal_access(session, principal, deal_id)
    if len(files) > item_service.MAX_UPLOAD_FILES:
        raise ProblemException(
            status=400,
            title="Too many files",
            detail=f"At most {item_service.MAX_UPLOAD_FILES} files per request.",
        )
    uploads = []
    for f in files:
        data = await f.read()
        if len(data) > item_service.MAX_UPLOAD_BYTES:
            raise ProblemException(
                status=413,
                title="File too large",
                detail=f"{f.filename!r} exceeds the 25 MB per-file limit.",
            )
        uploads.append(
            item_service.UploadedFile(
                filename=f.filename or "upload",
                content_type=f.content_type,
                data=data,
            )
        )
    items = await item_service.create_items(session, deal_id, uploads)

    settings = get_settings()
    if settings.ingest_mode == "inline":
        from alatris.pipeline.runner import run_item_pipeline
        from alatris.workers.tasks.refresh_views import trigger_refresh

        for item in items:
            await run_item_pipeline(session, str(item.id))
        await trigger_refresh(session, deal_id)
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
    principal: Annotated[Principal, Depends(get_current_principal)],
    item_type: Annotated[str | None, Query()] = None,
    sub_type: Annotated[str | None, Query()] = None,
    data_layer: Annotated[str | None, Query()] = None,
    item_status: Annotated[str | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> ItemListOut:
    """The database-view feed: items linked to the deal, filterable + paginated."""
    await require_deal_access(session, principal, deal_id)
    items, next_cursor = await item_service.list_items(
        session,
        deal_id,
        item_type=item_type,
        sub_type=sub_type,
        data_layer=data_layer,
        status=item_status,
        q=q,
        limit=limit,
        cursor=cursor,
    )
    parties = await item_service.parties_for_items(session, [item.id for item in items])
    return ItemListOut(
        items=[
            item_service.item_to_out(item, deal_id=deal_id, parties=parties.get(item.id))
            for item in items
        ],
        next_cursor=next_cursor,
    )


@router.get("/items/{item_id}", response_model=ItemOut)
async def get_item(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ItemOut:
    """Item detail with classification, extracted fields, and chunk count."""
    item = await item_service.get_item(session, item_id)
    deal_id = await item_service.get_item_deal_id(session, item.id)
    parties = await item_service.parties_for_items(session, [item.id])
    return item_service.item_to_out(item, deal_id=deal_id, parties=parties.get(item.id))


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


@router.post("/items/{item_id}/retry", response_model=ItemOut)
async def retry_item(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ItemOut:
    """Re-run the pipeline for a failed (or any) item; force-reprocesses it."""
    item = await item_service.retry_item(session, item_id)
    settings = get_settings()
    if settings.ingest_mode == "inline":
        from alatris.pipeline.runner import run_item_pipeline
        from alatris.workers.tasks.refresh_views import trigger_refresh

        await run_item_pipeline(session, str(item.id), force=True)
        deal_id = await item_service.get_item_deal_id(session, item.id)
        if deal_id:
            await trigger_refresh(session, deal_id)
        return item_service.item_to_out(item, deal_id=deal_id)
    item.status = "processing"
    await session.commit()
    from alatris.workers.tasks.process_item import process_item

    process_item.delay(str(item.id), True)
    deal_id = await item_service.get_item_deal_id(session, item.id)
    return item_service.item_to_out(item, deal_id=deal_id)


@router.get("/items/{item_id}/content", response_model=ItemContentOut)
async def get_item_content(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ItemContentOut:
    """Processed content for the browsable overview + in-document search.

    Returns the full extracted text and the post-chunking segments (with their
    heading trail), so the UI can render a clean spreadsheet/document view and
    search within the single document without round-trips.
    """
    item = await item_service.get_item(session, item_id)
    chunks = await item_service.list_item_chunks(session, item.id)
    metadata = item.item_metadata or {}
    return ItemContentOut(
        id=str(item.id),
        item_type=item.item_type,  # type: ignore[arg-type]
        sub_type=item.sub_type,  # type: ignore[arg-type]
        file_name=metadata.get("file_name"),
        content_text=item.content_text or "",
        chunks=[
            ItemContentChunk(
                id=str(chunk.id),
                chunk_index=chunk.chunk_index,
                section_path=chunk.section_path,
                text=chunk.chunk_text,
            )
            for chunk in chunks
        ],
    )


async def _stream_item_bytes(session: AsyncSession, item_id: str) -> Response:
    """Stream an item's stored bytes from the local object store."""
    item = await item_service.get_item(session, item_id)
    metadata = item.item_metadata or {}
    if not item.file_path:
        raise ProblemException(
            status=404, title="File not found", detail="This item has no stored file."
        )
    data = get_object_store().get(item.file_path)
    media_type = metadata.get("content_type") or "application/octet-stream"
    filename = metadata.get("file_name") or "download"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/items/{item_id}/file")
async def get_item_file(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> Response:
    """Serve an item's file (Phase 1 §3.2).

    Local backend streams the bytes; an S3/R2 backend 302-redirects to a
    time-limited signed URL so the client fetches directly from the store.
    """
    settings = get_settings()
    if settings.storage_backend != "local":
        item = await item_service.get_item(session, item_id)
        if not item.file_path:
            raise ProblemException(
                status=404, title="File not found", detail="This item has no stored file."
            )
        url = get_object_store().signed_url(item.file_path)
        return RedirectResponse(url, status_code=302)
    return await _stream_item_bytes(session, item_id)


@router.get("/items/{item_id}/raw")
async def get_item_raw(
    item_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> Response:
    """Stream the raw uploaded bytes for an item (source viewer / download)."""
    return await _stream_item_bytes(session, item_id)
