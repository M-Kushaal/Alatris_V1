"""Tests for Phase 1 hardening: detection, extraction, caps, retry, reclassify."""

from __future__ import annotations

from httpx import AsyncClient

from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.structured import extract_term_sheet

EML_WITH_ATTACHMENT = (
    b"From: banker@firm.com\r\nTo: counterparty@buyer.com\r\nSubject: Project Falcon\r\n"
    b"MIME-Version: 1.0\r\n"
    b'Content-Type: multipart/mixed; boundary="BNDRY"\r\n\r\n'
    b"--BNDRY\r\nContent-Type: text/plain\r\n\r\nHello team, see the attached note.\r\n"
    b"--BNDRY\r\nContent-Type: text/plain\r\n"
    b'Content-Disposition: attachment; filename="note.txt"\r\n\r\n'
    b"Attachment body content here.\r\n--BNDRY--\r\n"
)


async def _deal(client: AsyncClient, codename: str) -> str:
    r = await client.post("/v1/deals", json={"codename": codename, "mandate_type": "sell_side"})
    return r.json()["id"]


def test_detect_magic_bytes() -> None:
    assert detect("x.bin", None, b"%PDF-1.7\n...").format == "pdf"
    assert detect("x.bin", None, b"\x89PNG\r\n").format == "image"
    bad = detect("mystery.bin", None, b"\x00\x01\x02random")
    assert bad.supported is False


def test_classify_uncertain_on_neutral_doc() -> None:
    result = classify_item("just some neutral notes", "notes.txt", detect("notes.txt"))
    assert result.sub_type is None
    assert result.uncertain is True


def test_txt_transcript_detected() -> None:
    transcript = b"Alice: Hello everyone.\nBob: Hi Alice.\nAlice: Let's begin the review.\n"
    detection = detect("call.txt", "text/plain", transcript)
    assert detection.format == "txt"
    assert detection.item_type == "transcript"
    # A plain prose .txt stays a document.
    prose = b"This is just a paragraph of notes without any speakers at all."
    assert detect("memo.txt", "text/plain", prose).item_type == "document"


def test_structured_rich_shape_and_flags() -> None:
    fields = extract_term_sheet(
        "Buyer Apex Capital offers a purchase price of $100m for a share purchase."
    )
    assert fields["price"]["value"] == "$100m"
    assert fields["price"]["flagged"] is False  # 0.9 confidence
    assert fields["buyer_name"]["flagged"] is True  # 0.78 confidence
    assert fields["price"]["source_quote"] is not None


async def test_upload_rejects_too_many_files(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Caps Co")
    files = [("files", (f"f{i}.txt", b"x", "text/plain")) for i in range(51)]
    resp = await client.post(f"/v1/deals/{deal_id}/items", files=files)
    assert resp.status_code == 400


async def test_upload_rejects_oversize_file(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Big File Co")
    big = b"x" * (26 * 1024 * 1024)
    resp = await client.post(
        f"/v1/deals/{deal_id}/items", files=[("files", ("big.txt", big, "text/plain"))]
    )
    assert resp.status_code == 413


async def test_unsupported_file_fails_then_retry(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Unsupported Co")
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[
            ("files", ("mystery.bin", b"\x00\x01\x02not a real format", "application/octet-stream"))
        ],
    )
    item = upload.json()["items"][0]
    assert item["status"] == "failed"
    assert item["failure"]["reason"] == "unsupported_type"

    retry = await client.post(f"/v1/items/{item['id']}/retry")
    assert retry.status_code == 200
    assert retry.json()["status"] == "failed"  # still unsupported, graceful


async def test_eml_attachment_becomes_child_item(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Attach Co")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("mail.eml", EML_WITH_ATTACHMENT, "message/rfc822"))],
    )
    items = (await client.get(f"/v1/deals/{deal_id}/items")).json()["items"]
    assert len(items) == 2  # parent email + child attachment
    assert any(i["file_name"] == "note.txt" for i in items)
    assert any(i["item_type"] == "email" for i in items)


async def test_reclassify_to_term_sheet_extracts_fields(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Reclass Co")
    # Neutral text (no trigger keywords) → classified as document.
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[
            ("files", ("memo.txt", b"Apex Capital. Amount $100m cash. Delaware.", "text/plain"))
        ],
    )
    item = upload.json()["items"][0]
    assert item["sub_type"] != "term_sheet"

    patched = await client.patch(f"/v1/items/{item['id']}", json={"sub_type": "term_sheet"})
    body = patched.json()
    assert body["sub_type"] == "term_sheet"
    assert "price" in body["extracted_fields"]


async def test_item_content_endpoint(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Content Co")
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[
            (
                "files",
                ("notes.txt", b"Section one.\n\nSection two has more detail.", "text/plain"),
            )
        ],
    )
    item_id = upload.json()["items"][0]["id"]

    content = await client.get(f"/v1/items/{item_id}/content")
    assert content.status_code == 200
    body = content.json()
    assert "Section two" in body["content_text"]
    assert len(body["chunks"]) >= 1
    assert all("text" in chunk for chunk in body["chunks"])


async def test_item_file_endpoint_streams_local(client: AsyncClient) -> None:
    deal_id = await _deal(client, "File Co")
    upload = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("doc.txt", b"hello bytes", "text/plain"))],
    )
    item_id = upload.json()["items"][0]["id"]
    resp = await client.get(f"/v1/items/{item_id}/file")
    assert resp.status_code == 200
    assert resp.content == b"hello bytes"


async def test_list_status_filter_and_pagination(client: AsyncClient) -> None:
    deal_id = await _deal(client, "Page Co")
    for i in range(3):
        await client.post(
            f"/v1/deals/{deal_id}/items",
            files=[("files", (f"doc{i}.txt", b"some content here", "text/plain"))],
        )
    ready = (await client.get(f"/v1/deals/{deal_id}/items?status=ready")).json()
    assert len(ready["items"]) == 3

    page1 = (await client.get(f"/v1/deals/{deal_id}/items?limit=2")).json()
    assert len(page1["items"]) == 2
    assert page1["next_cursor"] is not None
    page2 = (
        await client.get(f"/v1/deals/{deal_id}/items?limit=2&cursor={page1['next_cursor']}")
    ).json()
    assert len(page2["items"]) == 1
