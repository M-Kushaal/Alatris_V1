"""Query router: streamed, cited answers over a deal's corpus (SSE)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.db import get_session
from alatris.retrieval.answer import generate_answer
from alatris.retrieval.context import assemble_context
from alatris.retrieval.intent import classify_intent
from alatris.retrieval.rerank import rerank
from alatris.retrieval.retrieve import hybrid_retrieve
from alatris.schemas.query import QueryRequest
from alatris.services import deals as deal_service

router = APIRouter(prefix="/v1", tags=["query"])


def _sse(event: dict[str, Any]) -> str:
    """Format an event dict as a Server-Sent Events frame."""
    return f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"


@router.post("/deals/{deal_id}/query")
async def query_deal(
    deal_id: str,
    payload: QueryRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> StreamingResponse:
    """Answer a question over the deal's corpus, streaming tokens + citations.

    All database work (deal check + hybrid retrieval) happens here, before the
    response streams, so the SSE generator needs no live session.
    """
    await require_deal_access(deal_id)
    await deal_service.get_deal(session, deal_id)  # 404s on unknown/invalid id

    intent = classify_intent(payload.question)
    chunks = await hybrid_retrieve(
        session,
        deal_id,
        payload.question,
        item_type=payload.item_type,
        sub_type=payload.sub_type,
        data_layer=payload.data_layer,
    )
    reranked = rerank(payload.question, chunks)
    assembly = assemble_context(reranked)

    async def event_stream() -> AsyncIterator[str]:
        yield _sse({"type": "intent", "intent": intent})
        async for event in generate_answer(payload.question, assembly, intent):
            yield _sse(event)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
