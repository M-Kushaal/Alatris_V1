"""Tests for Phase 2 hardening: citation validation, query_log, chunk endpoint."""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from alatris.models.query_log import QueryLog
from alatris.retrieval.answer import validate_answer

TS = b"TERM SHEET\n\n1. Purchase Price\nBuyer Apex Capital offers $100m.\n"


def test_validate_answer_counts() -> None:
    ctx = {"abc"}
    assert validate_answer("- claim [chunk:abc]", ctx) == {
        "uncited_claims": 0,
        "invalid_citations": 0,
    }
    assert validate_answer("- claim [chunk:deadbeef]", ctx)["invalid_citations"] == 1
    assert validate_answer("- naked claim with no marker", ctx)["uncited_claims"] == 1


async def _deal_with_ts(client: AsyncClient) -> str:
    deal_id = (
        await client.post("/v1/deals", json={"codename": "Q2", "mandate_type": "sell_side"})
    ).json()["id"]
    await client.post(f"/v1/deals/{deal_id}/items", files=[("files", ("ts.txt", TS, "text/plain"))])
    return deal_id


async def test_done_event_has_validation_metrics(client: AsyncClient) -> None:
    deal_id = await _deal_with_ts(client)
    resp = await client.post(
        f"/v1/deals/{deal_id}/query", json={"question": "what price did each buyer offer"}
    )
    body = resp.text
    assert '"uncited_claims": 0' in body
    assert '"invalid_citations": 0' in body
    assert '"latency_ms"' in body
    assert '"sources"' in body


async def test_query_log_written(client: AsyncClient, session_factory: async_sessionmaker) -> None:
    deal_id = await _deal_with_ts(client)
    await client.post(f"/v1/deals/{deal_id}/query", json={"question": "what is the price"})
    async with session_factory() as session:
        count = (await session.execute(select(func.count()).select_from(QueryLog))).scalar_one()
    assert count >= 1


async def test_query_emits_sse_error_event(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    deal_id = await _deal_with_ts(client)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("retrieval exploded")

    # Force a failure during retrieval; the endpoint should still answer 200 with
    # a structured SSE error event rather than a bare HTTP 500.
    monkeypatch.setattr("alatris.routers.query.rerank", boom)
    resp = await client.post(f"/v1/deals/{deal_id}/query", json={"question": "anything"})
    assert resp.status_code == 200
    assert '"type": "error"' in resp.text
    assert '"status": 500' in resp.text


async def test_chunk_endpoint_powers_citation_panel(client: AsyncClient) -> None:
    deal_id = await _deal_with_ts(client)
    resp = await client.post(f"/v1/deals/{deal_id}/query", json={"question": "purchase price"})
    # Pull a chunk_id from the first citation event.
    chunk_id = None
    for line in resp.text.splitlines():
        if line.startswith("data:"):
            event = json.loads(line[5:])
            if event.get("type") == "citation":
                chunk_id = event["chunk_id"]
                break
    assert chunk_id is not None

    detail = await client.get(f"/v1/chunks/{chunk_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == chunk_id
    assert body["file_url"].endswith("/raw")
    assert "Apex Capital" in body["text"] or "Purchase Price" in body["text"]
