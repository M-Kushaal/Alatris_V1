"""Rebuild the precomputed dashboard view tables for a deal (Phase 5 §2.1).

Never runs in the request path. The buyer-pipeline status derivation
(:func:`derive_pipeline_status`) is a pure function so the rule matrix is unit
tested without a database. ``refresh_views`` wipes and rebuilds every view row
for one deal — cheap at v1 scale and trivially correct (no incremental drift).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.views import ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline

DEAL_LINK_TYPE = "belongs_to_deal"
SILENT_DAYS = 14
_SNIPPET_LEN = 200
# A thread with no email for this many days is flagged as a coverage gap.
THREAD_SILENT_DAYS = SILENT_DAYS
_THREAD_PREFIX_RE = re.compile(r"^(?:re|fwd|fw)\s*:\s*", re.IGNORECASE)

# Pipeline status ladder (later = further along the deal). The highest-ranked
# status implied by any evidence wins.
_STATUS_RANK: dict[str, int] = {
    "approached": 0,
    "nda_signed": 1,
    "cim_sent": 2,
    "ioi_received": 3,
    "term_sheet_received": 4,
    "declined": 5,
}

# A linked item of this sub-type is evidence the buyer reached this status.
_SUBTYPE_STATUS: dict[str, str] = {
    "nda": "nda_signed",
    "teaser": "cim_sent",
    "cim": "cim_sent",
    "ioi": "ioi_received",
    "loi": "term_sheet_received",
    "term_sheet": "term_sheet_received",
}


def derive_pipeline_status(
    *,
    base_status: str | None,
    linked_sub_types: list[str | None],
    last_contact_at: datetime | None,
    now: datetime,
) -> tuple[str, bool, int]:
    """Derive ``(status, silent, silent_days)`` for one buyer.

    ``base_status`` is the buyer's recorded ``deal.metadata.active_buyers``
    status; link evidence (``linked_sub_types``) can only advance it. A buyer
    with no communication for :data:`SILENT_DAYS` gets the silent overlay (which
    never applies to a terminal ``declined`` status).
    """
    candidates: list[str] = []
    if base_status is not None and base_status in _STATUS_RANK:
        candidates.append(base_status)
    for sub_type in linked_sub_types:
        mapped = _SUBTYPE_STATUS.get(sub_type or "")
        if mapped:
            candidates.append(mapped)
    status = max(candidates, key=lambda s: _STATUS_RANK[s]) if candidates else "approached"

    silent = False
    silent_days = 0
    if status != "declined" and last_contact_at is not None:
        # Tolerate naive timestamps from SQLite by assuming UTC.
        contact = last_contact_at if last_contact_at.tzinfo else last_contact_at.replace(tzinfo=UTC)
        days = (now - contact).days
        if days >= SILENT_DAYS:
            silent = True
            silent_days = days
    return status, silent, silent_days


async def _deal_items(session: AsyncSession, deal_id: uuid.UUID) -> list[Item]:
    """All ready items linked to the deal, newest first."""
    stmt = (
        select(Item)
        .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
        .where(
            ItemEntityLink.entity_id == deal_id,
            ItemEntityLink.link_type == DEAL_LINK_TYPE,
            Item.status == "ready",
        )
        .order_by(Item.item_ts.desc().nullslast(), Item.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def _items_for_entity(session: AsyncSession, entity_id: uuid.UUID) -> list[Item]:
    """Ready items linked to an entity (any non-deal link), newest first."""
    stmt = (
        select(Item)
        .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
        .where(
            ItemEntityLink.entity_id == entity_id,
            ItemEntityLink.link_type != DEAL_LINK_TYPE,
            Item.status == "ready",
        )
        .order_by(Item.item_ts.desc().nullslast(), Item.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


def _item_ts(item: Item) -> datetime | None:
    return item.item_ts or item.created_at


def _title(item: Item) -> str | None:
    meta = item.item_metadata or {}
    return meta.get("file_name") or meta.get("subject")


def _snippet(item: Item) -> str | None:
    text = (item.content_text or "").strip()
    if not text:
        return None
    return text[:_SNIPPET_LEN]


async def _company_for_item(session: AsyncSession, item_id: uuid.UUID) -> uuid.UUID | None:
    stmt = (
        select(Entity.id)
        .join(ItemEntityLink, ItemEntityLink.entity_id == Entity.id)
        .where(ItemEntityLink.item_id == item_id, Entity.entity_type == "company")
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def _termsheet_buyer(item: Item) -> str | None:
    """The buyer named on a term-sheet item (from structured extraction)."""
    meta = item.item_metadata or {}
    termsheet = meta.get("termsheet") or {}
    payload = termsheet.get("buyer_name")
    if isinstance(payload, dict) and payload.get("value"):
        return str(payload["value"])
    return (meta.get("extracted_fields") or {}).get("buyer_name")


async def _build_pipeline_rows(
    session: AsyncSession, deal: Entity, items: list[Item], now: datetime
) -> list[ViewBuyerPipeline]:
    metadata = deal.entity_metadata or {}
    buyers: list[dict[str, Any]] = list(metadata.get("active_buyers", []))
    rows: list[ViewBuyerPipeline] = []
    seen: set[str] = set()
    for buyer in buyers:
        entity_id_raw = buyer.get("entity_id")
        try:
            buyer_id = uuid.UUID(str(entity_id_raw)) if entity_id_raw else None
        except ValueError:
            buyer_id = None

        buyer_items = await _items_for_entity(session, buyer_id) if buyer_id else []
        sub_types = [item.sub_type for item in buyer_items]
        last_contact = (
            _item_ts(buyer_items[0]) if buyer_items else _parse_iso(buyer.get("last_contact"))
        )
        latest = buyer_items[0] if buyer_items else None
        status, silent, silent_days = derive_pipeline_status(
            base_status=buyer.get("status"),
            linked_sub_types=sub_types,
            last_contact_at=last_contact,
            now=now,
        )
        name = buyer.get("name") or "Unknown buyer"
        seen.add(name.strip().lower())
        rows.append(
            ViewBuyerPipeline(
                deal_id=deal.id,
                buyer_entity_id=buyer_id,
                buyer_name=name,
                status=status,
                silent=silent,
                silent_days=silent_days,
                last_contact_at=last_contact,
                latest_item_id=latest.id if latest else None,
                latest_snippet=_snippet(latest) if latest else None,
                items_count=len(buyer_items),
            )
        )

    # Surface term-sheet buyers that aren't entity-backed yet (a term sheet
    # reliably names its buyer even when resolution's precision guard declined to
    # mint a provisional entity). These rows have no buyer_entity_id.
    extra: dict[str, list[Item]] = {}
    for item in items:
        if item.sub_type != "term_sheet":
            continue
        name = _termsheet_buyer(item)
        if not name or name.strip().lower() in seen:
            continue
        extra.setdefault(name.strip(), []).append(item)
    for name, ts_items in extra.items():
        latest = ts_items[0]
        status, silent, silent_days = derive_pipeline_status(
            base_status=None,
            linked_sub_types=["term_sheet"],
            last_contact_at=_item_ts(latest),
            now=now,
        )
        rows.append(
            ViewBuyerPipeline(
                deal_id=deal.id,
                buyer_entity_id=None,
                buyer_name=name,
                status=status,
                silent=silent,
                silent_days=silent_days,
                last_contact_at=_item_ts(latest),
                latest_item_id=latest.id,
                latest_snippet=_snippet(latest),
                items_count=len(ts_items),
            )
        )
    return rows


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


async def _build_termsheet_rows(
    session: AsyncSession, deal: Entity, items: list[Item]
) -> list[ViewTermsheetMatrix]:
    rows: list[ViewTermsheetMatrix] = []
    for item in items:
        if item.sub_type != "term_sheet":
            continue
        meta = item.item_metadata or {}
        termsheet: dict[str, Any] = meta.get("termsheet", {})
        fields: dict[str, Any] = {}
        sources: dict[str, Any] = {}
        flagged: list[str] = []
        for field, payload in termsheet.items():
            if not isinstance(payload, dict):
                continue
            fields[field] = payload.get("value")
            if payload.get("source_quote"):
                sources[field] = payload["source_quote"]
            if payload.get("flagged"):
                flagged.append(field)
        rows.append(
            ViewTermsheetMatrix(
                deal_id=deal.id,
                item_id=item.id,
                buyer_name=fields.get("buyer_name"),
                fields=fields,
                sources=sources,
                flagged_fields=flagged,
                item_ts=_item_ts(item),
            )
        )
    return rows


async def _build_timeline_rows(
    session: AsyncSession, deal: Entity, items: list[Item]
) -> list[ViewTimeline]:
    rows: list[ViewTimeline] = []
    for item in items:
        rows.append(
            ViewTimeline(
                deal_id=deal.id,
                item_id=item.id,
                item_ts=_item_ts(item),
                item_type=item.item_type,
                sub_type=item.sub_type,
                title=_title(item),
                buyer_entity_id=await _company_for_item(session, item.id),
                snippet=_snippet(item),
            )
        )
    return rows


def _normalize_thread_subject(subject: str) -> str:
    """Strip Re:/Fwd: prefixes and normalise whitespace/case for thread grouping."""
    text = subject or ""
    previous = None
    while previous != text:
        previous = text
        text = _THREAD_PREFIX_RE.sub("", text.strip())
    return re.sub(r"\s+", " ", text).strip().lower()


async def detect_thread_silence_gaps(
    session: AsyncSession,
    deal_id: uuid.UUID,
    now: datetime,
    *,
    threshold_days: int = THREAD_SILENT_DAYS,
) -> list[tuple[str, datetime]]:
    """Email threads whose most recent message is >= ``threshold_days`` old.

    Groups the deal's ready email items by normalised subject and returns
    ``(display_subject, last_ts)`` per silent thread. Calendar-meeting gaps depend
    on connectors and are intentionally excluded (only ``item_type == 'email'``).
    """
    items = await _deal_items(session, deal_id)
    last_ts: dict[str, datetime] = {}
    display: dict[str, str] = {}
    for item in items:
        if item.item_type != "email":
            continue
        raw_subject = str((item.item_metadata or {}).get("subject") or _title(item) or "")
        key = _normalize_thread_subject(raw_subject)
        if not key:
            continue
        ts = _item_ts(item)
        if ts is None:
            continue
        display.setdefault(key, raw_subject.strip() or key)
        if key not in last_ts or ts > last_ts[key]:
            last_ts[key] = ts

    gaps: list[tuple[str, datetime]] = []
    for key, ts in last_ts.items():
        contact = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
        if (now - contact).days >= threshold_days:
            gaps.append((display[key], ts))
    return gaps


async def refresh_views(
    session: AsyncSession, deal_id: uuid.UUID, *, now: datetime | None = None
) -> dict[str, int]:
    """Wipe and rebuild every view row for one deal. Caller owns the transaction.

    Returns row counts per view plus ``gaps`` (thread-silence coverage gaps). A
    no-op (returns zeros) if the id is not a deal.
    """
    now = now or datetime.now(UTC)
    deal = await session.get(Entity, deal_id)
    if deal is None or deal.entity_type != "deal":
        return {"pipeline": 0, "termsheets": 0, "timeline": 0, "gaps": 0}

    for model in (ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline):
        await session.execute(
            delete(model)
            .where(model.deal_id == deal_id)
            .execution_options(synchronize_session=False)
        )
    # Recompute thread-silence gaps from scratch (the computable gap kind today).
    await session.execute(
        delete(CoverageGap)
        .where(CoverageGap.deal_id == deal_id, CoverageGap.kind == "thread_silent")
        .execution_options(synchronize_session=False)
    )

    items = await _deal_items(session, deal_id)
    pipeline_rows = await _build_pipeline_rows(session, deal, items, now)
    termsheet_rows = await _build_termsheet_rows(session, deal, items)
    timeline_rows = await _build_timeline_rows(session, deal, items)

    silent_threads = await detect_thread_silence_gaps(session, deal_id, now)
    gap_rows = [
        CoverageGap(
            deal_id=deal_id,
            kind="thread_silent",
            ref={"subject": subject, "datetime": last_ts.isoformat()},
        )
        for subject, last_ts in silent_threads
    ]

    session.add_all([*pipeline_rows, *termsheet_rows, *timeline_rows, *gap_rows])
    await session.flush()
    return {
        "pipeline": len(pipeline_rows),
        "termsheets": len(termsheet_rows),
        "timeline": len(timeline_rows),
        "gaps": len(gap_rows),
    }
