"""Tests for the deals endpoints."""

from __future__ import annotations

import uuid

from httpx import AsyncClient


async def test_deal_round_trip(client: AsyncClient) -> None:
    """POST then GET (list and by id) returns a consistent DealOut."""
    create_resp = await client.post(
        "/v1/deals",
        json={"codename": "Project Falcon", "mandate_type": "sell_side"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()

    assert created["codename"] == "Project Falcon"
    assert created["mandate_type"] == "sell_side"
    assert created["stage"] == "sourcing"
    assert created["item_count"] == 0
    assert created["last_activity_at"] is None
    # Address carries a random suffix for uniqueness: <slug>-<rand>@deals.<domain>.
    assert created["ingest_address"].startswith("project-falcon-")
    assert created["ingest_address"].endswith("@deals.alatris.ai")
    # id must be a valid UUID string.
    uuid.UUID(created["id"])

    # List.
    list_resp = await client.get("/v1/deals")
    assert list_resp.status_code == 200
    deals = list_resp.json()["deals"]
    assert any(d["id"] == created["id"] for d in deals)

    # Get by id.
    get_resp = await client.get(f"/v1/deals/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json() == created


async def test_get_unknown_deal_returns_problem(client: AsyncClient) -> None:
    """GET on an unknown id returns 404 application/problem+json."""
    unknown = str(uuid.uuid4())
    resp = await client.get(f"/v1/deals/{unknown}")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["status"] == 404
    assert body["title"] == "Deal not found"
    assert "type" in body


async def test_buy_side_mandate(client: AsyncClient) -> None:
    """A buy_side mandate is persisted and echoed back."""
    resp = await client.post(
        "/v1/deals",
        json={"codename": "Blue Ocean", "mandate_type": "buy_side"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["mandate_type"] == "buy_side"
    assert body["ingest_address"].startswith("blue-ocean-")
    assert body["ingest_address"].endswith("@deals.alatris.ai")


async def test_same_codename_deals_get_distinct_addresses(client: AsyncClient) -> None:
    """Two deals sharing a codename both create and get distinct ingest addresses."""
    payload = {"codename": "Project Falcon", "mandate_type": "sell_side"}
    first = await client.post("/v1/deals", json=payload)
    second = await client.post("/v1/deals", json=payload)
    assert first.status_code == 201
    assert second.status_code == 201  # no UNIQUE-constraint collision
    addr1 = first.json()["ingest_address"]
    addr2 = second.json()["ingest_address"]
    assert addr1 != addr2
    assert addr1.startswith("project-falcon-") and addr2.startswith("project-falcon-")
