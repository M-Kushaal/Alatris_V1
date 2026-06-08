"""Phase 5 dashboard router: buyer pipeline, term-sheet matrix, timeline.

These endpoints READ the precomputed view tables only (Phase 5 §2.2) and never
recompute on request — the one exception is a cold-start rebuild when a deal has
ready items but no view rows yet (e.g. data ingested before this phase). Every
response carries a ``Server-Timing`` header so latency is measurable.
"""

from __future__ import annotations

import csv
import io
import time
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.auth import Principal, get_current_principal, require_deal_access
from alatris.core.db import get_session
from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.views import ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline
from alatris.pipeline.structured import TERM_SHEET_FIELDS
from alatris.schemas.views import (
    BuyerPipelineRow,
    PipelineOut,
    TermsheetMatrixOut,
    TermsheetRow,
    TimelineOut,
    TimelineRow,
)
from alatris.services import deals as deal_service
from alatris.services.audit import write_audit
from alatris.views.onboarding import generate_onboarding_summary
from alatris.views.refresh import DEAL_LINK_TYPE, refresh_views

router = APIRouter(prefix="/v1", tags=["dashboards"], dependencies=[Depends(get_current_principal)])


def _timing(response: Response, started: float) -> None:
    response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.1f}"


async def _has_view_rows(session: AsyncSession, deal_id: uuid.UUID) -> bool:
    return bool(
        (await session.execute(select(exists().where(ViewTimeline.deal_id == deal_id)))).scalar()
    )


async def _has_ready_items(session: AsyncSession, deal_id: uuid.UUID) -> bool:
    stmt = select(
        exists().where(
            ItemEntityLink.entity_id == deal_id,
            ItemEntityLink.link_type == DEAL_LINK_TYPE,
            ItemEntityLink.item_id == Item.id,
            Item.status == "ready",
        )
    )
    return bool((await session.execute(stmt)).scalar())


async def _ensure_views(session: AsyncSession, deal_id: uuid.UUID) -> None:
    """Cold-start rebuild: only if rows are missing but ready items exist."""
    if await _has_view_rows(session, deal_id):
        return
    if await _has_ready_items(session, deal_id):
        await refresh_views(session, deal_id)


@router.get("/deals/{deal_id}/views/pipeline", response_model=PipelineOut)
async def get_pipeline_view(
    deal_id: str,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> PipelineOut:
    """Buyer pipeline: derived status, silent flag, last contact, latest snippet."""
    started = time.perf_counter()
    await require_deal_access(session, principal, deal_id)
    parsed = uuid.UUID(deal_id)
    await _ensure_views(session, parsed)

    rows = (
        (
            await session.execute(
                select(ViewBuyerPipeline)
                .where(ViewBuyerPipeline.deal_id == parsed)
                .order_by(ViewBuyerPipeline.buyer_name)
            )
        )
        .scalars()
        .all()
    )
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    _timing(response, started)
    return PipelineOut(
        rows=[
            BuyerPipelineRow(
                buyer_entity_id=str(r.buyer_entity_id) if r.buyer_entity_id else None,
                buyer_name=r.buyer_name,
                status=r.status,
                silent=r.silent,
                silent_days=r.silent_days,
                last_contact_at=r.last_contact_at,
                latest_item_id=str(r.latest_item_id) if r.latest_item_id else None,
                latest_snippet=r.latest_snippet,
                items_count=r.items_count,
            )
            for r in rows
        ],
        counts_by_status=counts,
    )


@router.get("/deals/{deal_id}/views/termsheets", response_model=TermsheetMatrixOut)
async def get_termsheet_matrix(
    deal_id: str,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> TermsheetMatrixOut:
    """Comparison matrix: one term sheet per row, fields with low-conf flags."""
    started = time.perf_counter()
    await require_deal_access(session, principal, deal_id)
    parsed = uuid.UUID(deal_id)
    await _ensure_views(session, parsed)

    rows = (
        (
            await session.execute(
                select(ViewTermsheetMatrix)
                .where(ViewTermsheetMatrix.deal_id == parsed)
                .order_by(ViewTermsheetMatrix.buyer_name)
            )
        )
        .scalars()
        .all()
    )
    _timing(response, started)
    return TermsheetMatrixOut(
        columns=[{"key": key, "label": label} for key, label in TERM_SHEET_FIELDS],
        rows=[
            TermsheetRow(
                item_id=str(r.item_id),
                buyer_name=r.buyer_name,
                fields=r.fields,
                sources=r.sources,
                flagged_fields=list(r.flagged_fields),
                item_ts=r.item_ts,
            )
            for r in rows
        ],
    )


@router.get("/deals/{deal_id}/views/timeline", response_model=TimelineOut)
async def get_timeline_view(
    deal_id: str,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query()] = None,
) -> TimelineOut:
    """Chronological item feed with coverage-gap markers; offset-paginated."""
    started = time.perf_counter()
    await require_deal_access(session, principal, deal_id)
    parsed = uuid.UUID(deal_id)
    await _ensure_views(session, parsed)

    offset = _parse_offset(cursor)
    rows = (
        (
            await session.execute(
                select(ViewTimeline)
                .where(ViewTimeline.deal_id == parsed)
                .order_by(ViewTimeline.item_ts.desc().nullslast(), ViewTimeline.id.desc())
                .offset(offset)
                .limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]

    out_rows = [
        TimelineRow(
            item_id=str(r.item_id),
            item_ts=r.item_ts,
            item_type=r.item_type,
            sub_type=r.sub_type,
            title=r.title,
            buyer_entity_id=str(r.buyer_entity_id) if r.buyer_entity_id else None,
            snippet=r.snippet,
        )
        for r in rows
    ]
    # Interleave open coverage gaps on the first page only (markers, not items).
    if offset == 0:
        out_rows = _merge_gaps(out_rows, await _open_gaps(session, parsed))

    _timing(response, started)
    return TimelineOut(
        rows=out_rows,
        next_cursor=str(offset + limit) if has_more else None,
    )


def _parse_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(0, int(cursor))
    except ValueError:
        return 0


async def _open_gaps(session: AsyncSession, deal_id: uuid.UUID) -> list[TimelineRow]:
    gaps = (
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
    out: list[TimelineRow] = []
    for gap in gaps:
        ref = gap.ref or {}
        when = ref.get("datetime")
        ts: datetime | None = None
        if when:
            try:
                ts = datetime.fromisoformat(str(when))
            except ValueError:
                ts = None
        label = (
            "Meeting with no transcript"
            if gap.kind == "meeting_no_transcript"
            else "Thread went silent"
        )
        out.append(
            TimelineRow(
                item_id=str(gap.id),
                item_ts=ts,
                item_type="gap",
                sub_type=gap.kind,
                title=f"{label}: {ref.get('subject', 'an event')}",
                buyer_entity_id=None,
                snippet=None,
                is_gap=True,
            )
        )
    return out


def _sort_key(row: TimelineRow) -> tuple[int, float]:
    """Comparable key tolerant of None and naive/aware timestamps."""
    if row.item_ts is None:
        return (0, 0.0)
    ts = row.item_ts if row.item_ts.tzinfo else row.item_ts.replace(tzinfo=UTC)
    return (1, ts.timestamp())


def _merge_gaps(rows: list[TimelineRow], gaps: list[TimelineRow]) -> list[TimelineRow]:
    """Merge gap markers into the (desc-ordered) timeline by timestamp."""
    if not gaps:
        return rows
    combined = [*rows, *gaps]
    combined.sort(key=_sort_key, reverse=True)
    return combined


@router.post("/deals/{deal_id}/views/refresh", response_model=dict)
async def force_refresh_views(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, int]:
    """Force a full rebuild of this deal's views (operational / post-backfill)."""
    await require_deal_access(session, principal, deal_id)
    await deal_service.get_deal(session, deal_id)  # 404 on unknown id
    return await refresh_views(session, uuid.UUID(deal_id))


def _csv(header: list[str], rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


@router.get("/deals/{deal_id}/export")
async def export_deal(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> Response:
    """Export the deal as a zip of three CSVs (items index, term sheets, timeline).

    Index only — raw files are intentionally excluded (Phase 5 §2.5). Every
    export writes an audit row.
    """
    await require_deal_access(session, principal, deal_id)
    deal = await deal_service.get_deal(session, deal_id)
    parsed = uuid.UUID(deal_id)
    await _ensure_views(session, parsed)

    timeline = (
        (
            await session.execute(
                select(ViewTimeline)
                .where(ViewTimeline.deal_id == parsed)
                .order_by(ViewTimeline.item_ts.desc().nullslast())
            )
        )
        .scalars()
        .all()
    )
    termsheets = (
        (
            await session.execute(
                select(ViewTermsheetMatrix).where(ViewTermsheetMatrix.deal_id == parsed)
            )
        )
        .scalars()
        .all()
    )

    items_csv = _csv(
        ["item_id", "item_ts", "item_type", "sub_type", "title"],
        [
            [str(r.item_id), _iso(r.item_ts), r.item_type, r.sub_type or "", r.title or ""]
            for r in timeline
        ],
    )
    field_keys = [key for key, _ in TERM_SHEET_FIELDS]
    field_labels = [label for _, label in TERM_SHEET_FIELDS]
    termsheet_csv = _csv(
        ["item_id", *field_labels, "flagged_fields"],
        [
            [
                str(r.item_id),
                *[str(r.fields.get(key, "")) for key in field_keys],
                "; ".join(r.flagged_fields),
            ]
            for r in termsheets
        ],
    )
    timeline_csv = _csv(
        ["item_ts", "item_type", "sub_type", "title", "snippet"],
        [
            [
                _iso(r.item_ts),
                r.item_type,
                r.sub_type or "",
                r.title or "",
                (r.snippet or "").replace("\n", " "),
            ]
            for r in timeline
        ],
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("items_index.csv", items_csv)
        zf.writestr("termsheet_matrix.csv", termsheet_csv)
        zf.writestr("timeline.csv", timeline_csv)

    await write_audit(
        session,
        actor="user",
        action="export_generated",
        target_type="deal",
        target_id=deal_id,
        detail={"items": len(timeline), "termsheets": len(termsheets)},
    )
    await session.flush()

    slug = deal_service.slugify(deal.codename)
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}-export.zip"'},
    )


@router.get("/deals/{deal_id}/graph")
async def get_deal_graph(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, object]:
    """Deal-scoped relationship subgraph (Cytoscape shape) from Neo4j.

    Returns a degraded payload (``available=false``) when Neo4j is disabled or
    unreachable so the page can show a clear degraded state (Phase 5 §2.4).
    """
    from alatris.intelligence.graph_sync import fetch_deal_graph

    await require_deal_access(session, principal, deal_id)
    await deal_service.get_deal(session, deal_id)  # 404 on unknown id
    return fetch_deal_graph(deal_id)


@router.get("/deals/{deal_id}/onboarding-summary")
async def get_onboarding_summary(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, object]:
    """The stored 'here's what we found' summary, or null if not generated yet."""
    await require_deal_access(session, principal, deal_id)
    deal = await deal_service.get_deal(session, deal_id)
    entity = await session.get(Entity, uuid.UUID(deal.id))
    summary = (entity.entity_metadata or {}).get("onboarding_summary") if entity else None
    return {"summary": summary}


@router.post("/deals/{deal_id}/onboarding-summary")
async def regenerate_onboarding_summary(
    deal_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, object]:
    """Regenerate the onboarding summary from the deal's current data."""
    await require_deal_access(session, principal, deal_id)
    await deal_service.get_deal(session, deal_id)  # 404 on unknown id
    parsed = uuid.UUID(deal_id)
    await _ensure_views(session, parsed)
    summary = await generate_onboarding_summary(session, parsed)
    return {"summary": summary}
