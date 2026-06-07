"""End-to-end tests for the items endpoints (inline ingest mode)."""

from __future__ import annotations

import uuid

from httpx import AsyncClient

TERM_SHEET = (
    b"TERM SHEET\n\n"
    b"1. Purchase Price\nThe purchase price is $100m.\n\n"
    b"2. Exclusivity\nSixty days of exclusivity.\n"
)


async def _create_deal(client: AsyncClient, codename: str = "Project Falcon") -> str:
    resp = await client.post("/v1/deals", json={"codename": codename, "mandate_type": "sell_side"})
    assert resp.status_code == 201
    return resp.json()["id"]


async def test_upload_processes_and_classifies(client: AsyncClient) -> None:
    """Uploading a term sheet processes it inline and classifies it correctly."""
    deal_id = await _create_deal(client)

    resp = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("term_sheet.txt", TERM_SHEET, "text/plain"))],
    )
    assert resp.status_code == 201
    items = resp.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["status"] == "ready"
    assert item["item_type"] == "document"
    assert item["sub_type"] == "term_sheet"
    assert item["data_layer"] == "primary"
    assert item["source"] == "upload"
    assert item["file_name"] == "term_sheet.txt"
    assert item["chunk_count"] >= 2
    uuid.UUID(item["id"])

    # Vectors were upserted to the (in-memory) store.
    from alatris.core.vectors import get_vector_store

    assert get_vector_store().count() >= 2


async def test_list_and_filter_items(client: AsyncClient) -> None:
    deal_id = await _create_deal(client, "Blue Ocean")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("ts.txt", TERM_SHEET, "text/plain"))],
    )
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("intro.eml", b"Hi team, kicking off the process.", "message/rfc822"))],
    )

    all_items = (await client.get(f"/v1/deals/{deal_id}/items")).json()["items"]
    assert len(all_items) == 2

    emails = (await client.get(f"/v1/deals/{deal_id}/items?item_type=email")).json()["items"]
    assert len(emails) == 1
    assert emails[0]["item_type"] == "email"

    term_sheets = (await client.get(f"/v1/deals/{deal_id}/items?sub_type=term_sheet")).json()[
        "items"
    ]
    assert len(term_sheets) == 1


async def test_deal_item_count_reflects_uploads(client: AsyncClient) -> None:
    deal_id = await _create_deal(client, "Atlas")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("ts.txt", TERM_SHEET, "text/plain"))],
    )
    deal = (await client.get(f"/v1/deals/{deal_id}")).json()
    assert deal["item_count"] == 1
    assert deal["last_activity_at"] is not None


async def test_reclassify_item(client: AsyncClient) -> None:
    deal_id = await _create_deal(client, "Reclassify Co")
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("doc.txt", b"Some neutral document text.", "text/plain"))],
    )
    item_id = upload.json()["items"][0]["id"]

    patched = await client.patch(
        f"/v1/items/{item_id}", json={"sub_type": "nda", "data_layer": "secondary"}
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["sub_type"] == "nda"
    assert body["data_layer"] == "secondary"


async def test_get_raw_returns_bytes(client: AsyncClient) -> None:
    deal_id = await _create_deal(client, "Raw Co")
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("ts.txt", TERM_SHEET, "text/plain"))],
    )
    item_id = upload.json()["items"][0]["id"]

    raw = await client.get(f"/v1/items/{item_id}/raw")
    assert raw.status_code == 200
    assert raw.content == TERM_SHEET


async def test_unknown_item_returns_problem(client: AsyncClient) -> None:
    resp = await client.get(f"/v1/items/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")


async def test_upload_to_unknown_deal_returns_404(client: AsyncClient) -> None:
    resp = await client.post(
        f"/v1/deals/{uuid.uuid4()}/items",
        files=[("files", ("ts.txt", TERM_SHEET, "text/plain"))],
    )
    assert resp.status_code == 404
