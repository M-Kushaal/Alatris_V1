"""End-to-end tests for the deal query (SSE) endpoint."""

from __future__ import annotations

import uuid

from httpx import AsyncClient

APEX_TS = b"TERM SHEET\n\n1. Purchase Price\nBuyer Apex Capital offers a purchase price of $100m.\n"
ORION_TS = (
    b"TERM SHEET\n\n1. Purchase Price\nBuyer Orion Partners offers a purchase price of $120m.\n"
)


async def _deal_with_term_sheets(client: AsyncClient) -> str:
    deal_id = (
        await client.post(
            "/v1/deals", json={"codename": "Project Falcon", "mandate_type": "sell_side"}
        )
    ).json()["id"]
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("apex_ts.txt", APEX_TS, "text/plain"))],
    )
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("orion_ts.txt", ORION_TS, "text/plain"))],
    )
    return deal_id


async def test_query_streams_cited_answer(client: AsyncClient) -> None:
    deal_id = await _deal_with_term_sheets(client)

    resp = await client.post(
        f"/v1/deals/{deal_id}/query",
        json={"question": "What price did each buyer offer?"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    body = resp.text
    assert "event: intent" in body
    assert "event: token" in body
    assert "event: citation" in body
    assert "event: done" in body
    # Both buyers' figures were retrieved and surfaced.
    assert "100m" in body
    assert "120m" in body
    # Comparison intent detected for an "each buyer" question.
    assert '"intent": "comparison"' in body


async def test_query_empty_deal_says_so(client: AsyncClient) -> None:
    deal_id = (
        await client.post("/v1/deals", json={"codename": "Empty", "mandate_type": "buy_side"})
    ).json()["id"]
    resp = await client.post(f"/v1/deals/{deal_id}/query", json={"question": "What is the price?"})
    assert resp.status_code == 200
    # Answer streams token-by-token, so check a single-token substring.
    assert "couldn't" in resp.text
    assert "event: citation" not in resp.text  # nothing to cite on an empty deal
    assert "event: done" in resp.text


async def test_query_unknown_deal_returns_404(client: AsyncClient) -> None:
    resp = await client.post(f"/v1/deals/{uuid.uuid4()}/query", json={"question": "anything"})
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
