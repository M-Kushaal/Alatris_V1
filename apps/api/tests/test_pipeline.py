"""Unit tests for the ingestion pipeline pure functions."""

from __future__ import annotations

from alatris.pipeline.chunk import chunk_item
from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.embed import embed_text, embed_texts


def test_detect_by_extension() -> None:
    assert detect("intro.eml").item_type == "email"
    assert detect("call.vtt").item_type == "transcript"
    assert detect("memo.pdf").item_type == "document"
    assert detect("notes.txt").is_text is True
    assert detect("scan.pdf").is_text is False


def test_classify_term_sheet() -> None:
    text = "TERM SHEET\n\nThe purchase price is $100m with a 60 day exclusivity period."
    result = classify_item(text, "ts.txt", detect("ts.txt"))
    assert result.item_type == "document"
    assert result.sub_type == "term_sheet"
    assert result.data_layer == "primary"


def test_classify_research_is_secondary() -> None:
    text = "Equity research note: sector outlook for industrials."
    result = classify_item(text, "research.txt", detect("research.txt"))
    assert result.sub_type == "research"
    assert result.data_layer == "secondary"


def test_chunk_term_sheet_splits_by_clause() -> None:
    text = (
        "TERM SHEET\n\n"
        "1. Purchase Price\nThe price is $100m.\n\n"
        "2. Exclusivity\nSixty days of exclusivity.\n\n"
        "3. Governing Law\nDelaware law applies.\n"
    )
    chunks = chunk_item("document", "term_sheet", text)
    assert len(chunks) == 3
    assert chunks[0].section_path == "1. Purchase Price"
    assert all(c.token_count > 0 for c in chunks)


def test_chunk_email_strips_quoted_history() -> None:
    text = "Hi team, see the latest draft attached.\n\n> On Monday, someone wrote:\n> old content"
    chunks = chunk_item("email", None, text)
    assert len(chunks) == 1
    assert "old content" not in chunks[0].text


def test_embed_is_deterministic_unit_vector() -> None:
    v1 = embed_text("apex capital term sheet", dim=8)
    v2 = embed_text("apex capital term sheet", dim=8)
    assert v1 == v2
    assert len(v1) == 8
    norm = sum(x * x for x in v1) ** 0.5
    assert abs(norm - 1.0) < 1e-6


def test_embed_texts_preserves_order_and_count() -> None:
    vectors = embed_texts(["one", "two", "three"], dim=8)
    assert len(vectors) == 3
    assert all(len(v) == 8 for v in vectors)
