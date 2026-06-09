"""The "here's what we found" first-load summary (Phase 5 §2.3).

Generated once when a backfill completes (and regenerable on demand). It reads
the deal's precomputed view tables plus coverage gaps and composes a structured
summary — buyers identified with counts, term sheets received with a one-line
comparison teaser, communication volume, and detected gaps — stored on
``deal.metadata.onboarding_summary``.

Every value is derived from real ingested data. The narrative ``headline`` is the
seam where the gateway ``answer`` route (with citation rules) replaces the
deterministic sentence once a model is wired; the structured facts stay the same.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.gateway import Route, get_gateway
from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.views import ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline
from alatris.prompts.onboarding import ONBOARDING_SYSTEM


def _teaser(rows: list[ViewTermsheetMatrix]) -> str | None:
    """One-line price-range teaser across received term sheets (no recommendation)."""
    priced = [
        (r.buyer_name or "A buyer", r.fields.get("price")) for r in rows if r.fields.get("price")
    ]
    if not priced:
        return None
    if len(priced) == 1:
        name, price = priced[0]
        return f"{name} proposed {price}."
    parts = ", ".join(f"{name} {price}" for name, price in priced)
    return f"{len(priced)} term sheets received — {parts}."


def _facts_prompt(
    deal_name: str,
    buyers: list[ViewBuyerPipeline],
    termsheets: list[ViewTermsheetMatrix],
    item_total: int,
    comms: int,
    silent: int,
    gaps: list[CoverageGap],
) -> str:
    """Render the computed deal facts into a prompt for the answer route.

    Term-sheet ``item_id``s are surfaced as ``[chunk:<id>]`` citation anchors so
    the model can attribute value figures to a source; no ids are invented.
    """
    buyer_lines = [
        f"- {b.buyer_name} (status={b.status}{', silent' if b.silent else ''})" for b in buyers
    ] or ["- none identified"]
    ts_lines = [
        f"- {ts.buyer_name or 'A buyer'}: "
        + (", ".join(f"{k}={v}" for k, v in (ts.fields or {}).items()) or "no extracted fields")
        + f" [chunk:{ts.item_id}]"
        for ts in termsheets
    ] or ["- none received"]
    gap_lines = [f"- {gap.kind}: {(gap.ref or {}).get('subject', 'an event')}" for gap in gaps] or [
        "- none detected"
    ]
    return (
        f"DEAL: {deal_name}\n"
        f"COUNTS: {len(buyers)} buyers ({silent} silent), {len(termsheets)} term sheets, "
        f"{item_total} items, {comms} communications.\n\n"
        "BUYERS:\n" + "\n".join(buyer_lines) + "\n\n"
        "TERM SHEETS:\n" + "\n".join(ts_lines) + "\n\n"
        "GAPS:\n" + "\n".join(gap_lines)
    )


async def generate_onboarding_summary(session: AsyncSession, deal_id: uuid.UUID) -> dict[str, Any]:
    """Compute and persist the onboarding summary on the deal. Returns it."""
    deal = await session.get(Entity, deal_id)
    if deal is None or deal.entity_type != "deal":
        return {}

    buyers = list(
        (
            await session.execute(
                select(ViewBuyerPipeline).where(ViewBuyerPipeline.deal_id == deal_id)
            )
        ).scalars()
    )
    termsheets = list(
        (
            await session.execute(
                select(ViewTermsheetMatrix).where(ViewTermsheetMatrix.deal_id == deal_id)
            )
        ).scalars()
    )
    item_total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ViewTimeline)
                .where(ViewTimeline.deal_id == deal_id)
            )
        ).scalar_one()
    )
    comms = int(
        (
            await session.execute(
                select(func.count())
                .select_from(ViewTimeline)
                .where(ViewTimeline.deal_id == deal_id, ViewTimeline.item_type == "email")
            )
        ).scalar_one()
    )
    gaps = list(
        (
            await session.execute(
                select(CoverageGap).where(
                    CoverageGap.deal_id == deal_id, CoverageGap.resolved_at.is_(None)
                )
            )
        ).scalars()
    )

    silent = sum(1 for b in buyers if b.silent)
    # Deterministic headline — the mock value AND the paid fallback (defensive on
    # an empty model response). Tests assert this exact string in mock mode.
    headline = (
        f"Found {len(buyers)} buyer{'s' if len(buyers) != 1 else ''}, "
        f"{len(termsheets)} term sheet{'s' if len(termsheets) != 1 else ''}, "
        f"and {item_total} item{'s' if item_total != 1 else ''} for {deal.name}."
    )
    if get_gateway().mode != "mock":
        facts_prompt = _facts_prompt(deal.name, buyers, termsheets, item_total, comms, silent, gaps)
        narrative = get_gateway().complete(Route.ANSWER, ONBOARDING_SYSTEM, facts_prompt).strip()
        if narrative:
            headline = narrative
    summary: dict[str, Any] = {
        "headline": headline,
        "buyers_count": len(buyers),
        "buyers_silent": silent,
        "termsheets_count": len(termsheets),
        "termsheet_teaser": _teaser(termsheets),
        "items_count": item_total,
        "communications_count": comms,
        "coverage_gaps": [
            {
                "kind": gap.kind,
                "subject": (gap.ref or {}).get("subject", "an event"),
            }
            for gap in gaps
        ],
        "generated_at": datetime.now(UTC).isoformat(),
    }

    metadata = dict(deal.entity_metadata or {})
    metadata["onboarding_summary"] = summary
    deal.entity_metadata = metadata
    await session.flush()
    return summary


async def ensure_onboarding_summary(session: AsyncSession, deal_id: uuid.UUID) -> dict[str, Any]:
    """Generate the onboarding summary if the deal doesn't have one yet.

    Called automatically when a deal's views are rebuilt (i.e. after a backfill
    completes), so the "here's what we found" summary appears without a button
    click. Returns the existing summary unchanged when one is already present;
    the explicit regenerate endpoint forces a fresh one.
    """
    deal = await session.get(Entity, deal_id)
    if deal is None or deal.entity_type != "deal":
        return {}
    existing: dict[str, Any] | None = (deal.entity_metadata or {}).get("onboarding_summary")
    if existing:
        return existing
    return await generate_onboarding_summary(session, deal_id)
