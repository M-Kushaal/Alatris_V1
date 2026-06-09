"""Query router: streamed cited answers (SSE), query log, and chunk detail."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.db import get_session, get_sessionmaker
from alatris.core.gateway import Route, get_gateway
from alatris.core.problems import ProblemException
from alatris.intelligence.entity_context import build_facts_block, resolve_question_entities
from alatris.models.chunk import Chunk
from alatris.models.coverage_gap import CoverageGap
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.query_log import QueryLog
from alatris.prompts.answer import ANSWER_SYSTEM
from alatris.retrieval.answer import (
    TOKEN_RE,
    build_answer_prompt,
    citation_event,
    compose_answer,
    validate_answer,
)
from alatris.retrieval.context import ContextAssembly, ContextBlock, assemble_context
from alatris.retrieval.intent import Intent, classify_intent
from alatris.retrieval.rerank import rerank
from alatris.retrieval.retrieve import hybrid_retrieve
from alatris.schemas.query import ChunkOut, QueryRequest
from alatris.services import deals as deal_service

router = APIRouter(prefix="/v1", tags=["query"], dependencies=[Depends(get_current_principal)])

DEAL_LINK_TYPE = "belongs_to_deal"

_CITATION_RE = re.compile(r"\[chunk:([0-9a-fA-F-]+)\]")


_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse(event: dict[str, Any]) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"


def _error_stream(detail: str) -> StreamingResponse:
    """An SSE response carrying a single ``error`` event (Phase 2 §2.6)."""
    problem = {
        "type": "about:blank",
        "title": "Query failed",
        "status": 500,
        "detail": detail,
    }

    async def stream() -> AsyncIterator[str]:
        yield _sse({"type": "error", "problem": problem})

    return StreamingResponse(stream(), media_type="text/event-stream", headers=_SSE_HEADERS)


async def _coverage_gap_notes(session: AsyncSession, deal_id: uuid.UUID) -> list[str]:
    """Open coverage gaps rendered as known-gap sentences for the answer context."""
    rows = (
        (
            await session.execute(
                select(CoverageGap).where(
                    CoverageGap.deal_id == deal_id, CoverageGap.resolved_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    notes: list[str] = []
    for gap in rows:
        ref = gap.ref or {}
        subject = ref.get("subject", "an event")
        when = ref.get("datetime", "an unknown date")
        if gap.kind == "meeting_no_transcript":
            notes.append(f"A meeting on {when} ('{subject}') has no transcript attached.")
        else:
            notes.append(f"A thread ('{subject}') on {when} went silent.")
    return notes


async def _failed_item_count(session: AsyncSession, deal_id: uuid.UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(Item)
        .join(
            ItemEntityLink,
            and_(
                ItemEntityLink.item_id == Item.id,
                ItemEntityLink.entity_id == deal_id,
                ItemEntityLink.link_type == DEAL_LINK_TYPE,
            ),
        )
        .where(Item.status == "failed")
    )
    return int((await session.execute(stmt)).scalar_one())


@router.post("/deals/{deal_id}/query")
async def query_deal(
    deal_id: str,
    payload: QueryRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> StreamingResponse:
    """Answer a question over the deal's corpus, streaming tokens + citations.

    All DB work (retrieval, validation, query-log write) happens here before the
    response streams, so the SSE generator needs no live session.
    """
    await require_deal_access(session, principal, deal_id)
    await deal_service.get_deal(session, deal_id)  # 404s on unknown/invalid id

    started = time.perf_counter()
    try:
        intent = classify_intent(payload.question)
        chunks = await hybrid_retrieve(
            session,
            deal_id,
            payload.question,
            intent=intent,
            item_type=payload.item_type,
            sub_type=payload.sub_type,
            data_layer=payload.data_layer,
            entity_id=payload.entity_id,
        )
        reranked = rerank(payload.question, chunks)
        failed = await _failed_item_count(session, uuid.UUID(deal_id))
        gap_notes = await _coverage_gap_notes(session, uuid.UUID(deal_id))
        assembly = assemble_context(reranked, failed_items=failed, extra_gaps=gap_notes)
        # Entity-aware facts: resolve mentioned entities and attach a 1-hop block.
        mentioned = await resolve_question_entities(session, payload.question)
        facts = await build_facts_block(session, mentioned, uuid.UUID(deal_id))
        retrieval_ms = int((time.perf_counter() - started) * 1000)

        if get_gateway().mode != "mock":
            return _paid_stream(deal_id, payload, intent, assembly, facts, retrieval_ms, started)

        text, cited = compose_answer(payload.question, assembly, intent, facts=facts)
        metrics = validate_answer(text, {b.chunk_id for b in assembly.blocks})
        latency_ms = int((time.perf_counter() - started) * 1000)

        session.add(
            QueryLog(
                deal_id=uuid.UUID(deal_id),
                question=payload.question,
                intent=intent,
                latency_ms=latency_ms,
                first_token_ms=retrieval_ms,
                retrieval_ms=retrieval_ms,
                uncited_claims=metrics["uncited_claims"],
                invalid_citations=metrics["invalid_citations"],
            )
        )
        await session.flush()
    except Exception:  # pragma: no cover - defensive; surfaced as an SSE error
        # Stream a structured error event rather than a bare HTTP 500 so the
        # client's stream handler can render it (Phase 2 §2.6).
        return _error_stream("An error occurred while answering this question.")

    done = {
        "type": "done",
        "retrieval_ms": retrieval_ms,
        "first_token_ms": retrieval_ms,
        "latency_ms": latency_ms,
        "sources": len(cited),
        **metrics,
    }

    async def event_stream() -> AsyncIterator[str]:
        yield _sse({"type": "intent", "intent": intent})
        for token in TOKEN_RE.findall(text):
            yield _sse({"type": "token", "text": token})
        for block in cited:
            yield _sse(citation_event(block))
        yield _sse(done)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


async def _log_query_best_effort(
    deal_id: str,
    question: str,
    intent: Intent,
    *,
    latency_ms: int,
    first_token_ms: int,
    retrieval_ms: int,
    metrics: dict[str, int],
) -> None:
    """Write a QueryLog row in its own session; never raises into the stream."""
    try:
        async with get_sessionmaker()() as log_session:
            log_session.add(
                QueryLog(
                    deal_id=uuid.UUID(deal_id),
                    question=question,
                    intent=intent,
                    latency_ms=latency_ms,
                    first_token_ms=first_token_ms,
                    retrieval_ms=retrieval_ms,
                    uncited_claims=metrics["uncited_claims"],
                    invalid_citations=metrics["invalid_citations"],
                )
            )
            await log_session.commit()
    except Exception:  # pragma: no cover - logging must never break the stream
        pass


def _paid_stream(
    deal_id: str,
    payload: QueryRequest,
    intent: Intent,
    assembly: ContextAssembly,
    facts: str | None,
    retrieval_ms: int,
    started: float,
) -> StreamingResponse:
    """Paid mode: stream the answer route live, then emit citations + done.

    DB work is already done; the generator only does the model stream and a
    best-effort QueryLog write in a fresh session.
    """
    prompt = build_answer_prompt(payload.question, assembly, intent, facts)
    blocks_by_id: dict[str, ContextBlock] = {b.chunk_id: b for b in assembly.blocks}

    async def event_stream() -> AsyncIterator[str]:
        yield _sse({"type": "intent", "intent": intent})

        accumulated = ""
        first_token_ms = retrieval_ms
        seen_token = False
        async for delta in get_gateway().stream(Route.ANSWER, ANSWER_SYSTEM, prompt):
            if not delta:
                continue
            if not seen_token:
                first_token_ms = int((time.perf_counter() - started) * 1000)
                seen_token = True
            accumulated += delta
            yield _sse({"type": "token", "text": delta})

        emitted: set[str] = set()
        for cid in _CITATION_RE.findall(accumulated):
            if cid in blocks_by_id and cid not in emitted:
                emitted.add(cid)
                yield _sse(citation_event(blocks_by_id[cid]))

        metrics = validate_answer(accumulated, set(blocks_by_id))
        latency_ms = int((time.perf_counter() - started) * 1000)
        done = {
            "type": "done",
            "retrieval_ms": retrieval_ms,
            "first_token_ms": first_token_ms,
            "latency_ms": latency_ms,
            "sources": len(emitted),
            **metrics,
        }
        yield _sse(done)

        await _log_query_best_effort(
            deal_id,
            payload.question,
            intent,
            latency_ms=latency_ms,
            first_token_ms=first_token_ms,
            retrieval_ms=retrieval_ms,
            metrics=metrics,
        )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@router.get("/chunks/{chunk_id}", response_model=ChunkOut)
async def get_chunk(
    chunk_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _principal: Annotated[Principal, Depends(get_current_principal)],
) -> ChunkOut:
    """Chunk detail + prev/next neighbours for the citation panel."""
    try:
        parsed = uuid.UUID(chunk_id)
    except ValueError:
        raise ProblemException(status=404, title="Chunk not found", detail="Invalid id.") from None

    chunk = await session.get(Chunk, parsed)
    if chunk is None:
        raise ProblemException(status=404, title="Chunk not found", detail="No such chunk.")
    item = await session.get(Item, chunk.item_id)
    if item is None:  # pragma: no cover - FK guarantees presence
        raise ProblemException(status=404, title="Item not found", detail="No such item.")

    async def neighbour(index: int) -> str | None:
        stmt = select(Chunk.id).where(Chunk.item_id == chunk.item_id, Chunk.chunk_index == index)
        row = (await session.execute(stmt)).first()
        return str(row[0]) if row else None

    metadata = item.item_metadata or {}
    return ChunkOut(
        id=str(chunk.id),
        item_id=str(item.id),
        item_title=metadata.get("file_name"),
        item_ts=item.item_ts,
        data_layer=item.data_layer,  # type: ignore[arg-type]
        section_path=chunk.section_path,
        text=chunk.chunk_text,
        file_url=f"/v1/items/{item.id}/raw",
        prev_chunk_id=await neighbour(chunk.chunk_index - 1),
        next_chunk_id=await neighbour(chunk.chunk_index + 1),
    )
