"""Phase 5 tests: pipeline status derivation, flag propagation, refresh debounce,
dashboard views, export, and the degraded graph payload."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from alatris.models.audit_log import AuditLog
from alatris.views.refresh import derive_pipeline_status
from alatris.workers.tasks.refresh_views import refresh_is_debounced

TERM_SHEET_TXT = (
    b"TERM SHEET\n"
    b"Buyer Apex Capital offers a purchase price of $120,000,000 in cash.\n"
    b"This is a share purchase. A 10% escrow will be held over 18 months.\n"
    b"45-day exclusivity period. Governed by the laws of Delaware.\n"
)

NDA_TXT = (
    b"MUTUAL NON-DISCLOSURE AGREEMENT\n"
    b"This NDA is entered into between the parties to protect confidential\n"
    b"information disclosed during discussions. Confidentiality obligations apply.\n"
)


# --- unit: status derivation matrix ----------------------------------------


def test_derive_status_evidence_ladder() -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    # Evidence advances a base status; the highest-ranked evidence wins.
    assert derive_pipeline_status(
        base_status="in_contact", linked_sub_types=["term_sheet"], last_contact_at=now, now=now
    ) == ("term_sheet_received", False, 0)
    assert derive_pipeline_status(
        base_status=None, linked_sub_types=["nda"], last_contact_at=now, now=now
    ) == ("nda_signed", False, 0)
    assert derive_pipeline_status(
        base_status=None, linked_sub_types=["nda", "ioi"], last_contact_at=now, now=now
    ) == ("ioi_received", False, 0)
    # No evidence at all → approached.
    assert derive_pipeline_status(
        base_status=None, linked_sub_types=[], last_contact_at=None, now=now
    ) == ("approached", False, 0)


def test_derive_status_declined_is_terminal_and_skips_silent() -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    old = now - timedelta(days=30)
    status, silent, _ = derive_pipeline_status(
        base_status="declined", linked_sub_types=["nda"], last_contact_at=old, now=now
    )
    assert status == "declined"
    assert silent is False  # silent overlay never applies to declined


def test_derive_status_silent_overlay_at_14_days() -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    # 13 days → not silent; 14 days → silent (boundary).
    _, silent_13, _ = derive_pipeline_status(
        base_status="in_contact",
        linked_sub_types=["nda"],
        last_contact_at=now - timedelta(days=13),
        now=now,
    )
    status, silent_14, days = derive_pipeline_status(
        base_status="in_contact",
        linked_sub_types=["nda"],
        last_contact_at=now - timedelta(days=14),
        now=now,
    )
    assert silent_13 is False
    assert silent_14 is True
    assert days == 14
    assert status == "nda_signed"  # silent overlays, never replaces, the status


# --- unit: refresh debounce -------------------------------------------------


def test_refresh_debounce_collapses_burst() -> None:
    import fakeredis

    client = fakeredis.FakeRedis()
    deal_id = str(uuid.uuid4())
    # Three triggers in the same window → exactly one rebuild allowed.
    results = [refresh_is_debounced(deal_id, client=client, ttl=30) for _ in range(3)]
    assert results == [False, True, True]


# --- integration ------------------------------------------------------------


async def _deal(client: AsyncClient, name: str) -> str:
    return (
        await client.post("/v1/deals", json={"codename": name, "mandate_type": "sell_side"})
    ).json()["id"]


async def test_term_sheet_populates_views_and_flags(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Falcon")
    up = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("term.txt", TERM_SHEET_TXT, "text/plain"))],
    )
    assert up.json()["items"][0]["sub_type"] == "term_sheet"

    # Term-sheet matrix populated with a low-confidence flag on the fuzzy field.
    matrix = (await client.get(f"/v1/deals/{deal_id}/views/termsheets")).json()
    assert len(matrix["rows"]) == 1
    row = matrix["rows"][0]
    assert row["fields"].get("price")  # real parsed value
    assert "buyer_name" in row["flagged_fields"]  # 0.78 < 0.8 → flagged

    # Timeline populated; the item shows up.
    timeline = (await client.get(f"/v1/deals/{deal_id}/views/timeline")).json()
    assert any(r["item_type"] == "document" for r in timeline["rows"])

    # Pipeline reflects the buyer at term_sheet_received.
    pipeline = (await client.get(f"/v1/deals/{deal_id}/views/pipeline")).json()
    assert pipeline["rows"], "expected at least one buyer"
    assert any(
        "apex" in r["buyer_name"].lower() and r["status"] == "term_sheet_received"
        for r in pipeline["rows"]
    )


async def test_views_carry_server_timing_header(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Timing")
    resp = await client.get(f"/v1/deals/{deal_id}/views/pipeline")
    assert resp.status_code == 200
    assert "server-timing" in {k.lower() for k in resp.headers}


async def test_export_zip_has_three_csvs_and_audits(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    deal_id = await _deal(client, "Export Deal")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("term.txt", TERM_SHEET_TXT, "text/plain"))],
    )
    resp = await client.get(f"/v1/deals/{deal_id}/export")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
    assert set(names) == {"items_index.csv", "termsheet_matrix.csv", "timeline.csv"}

    async with session_factory() as session:
        audits = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "export_generated")))
            .scalars()
            .all()
        )
        assert any(a.target_id == deal_id for a in audits)


async def test_graph_degraded_when_neo4j_off(client: AsyncClient) -> None:
    """With Neo4j disabled (test default), the graph returns a degraded payload."""
    deal_id = await _deal(client, "Graph Deal")
    graph = (await client.get(f"/v1/deals/{deal_id}/graph")).json()
    assert graph["available"] is False
    assert graph["nodes"] == []
    assert graph["edges"] == []


async def test_onboarding_summary_auto_and_regenerate(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Summary Deal")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("term.txt", TERM_SHEET_TXT, "text/plain"))],
    )
    # Auto-generated on ingest (backfill completion) — appears without a button.
    before = (await client.get(f"/v1/deals/{deal_id}/onboarding-summary")).json()["summary"]
    assert before is not None
    assert before["termsheets_count"] == 1
    assert "headline" in before

    # The explicit endpoint forces a regenerate and returns a fresh summary.
    generated = (await client.post(f"/v1/deals/{deal_id}/onboarding-summary")).json()["summary"]
    assert generated["termsheets_count"] == 1
    assert generated["items_count"] >= 1
    assert "headline" in generated
