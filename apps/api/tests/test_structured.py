"""Unit tests for the deterministic term-sheet field extractor."""

from __future__ import annotations

from alatris.pipeline.structured import extract_term_sheet_fields

SAMPLE = (
    "TERM SHEET\n"
    "Buyer Apex Capital offers a purchase price of $100m in cash for a share purchase.\n"
    "Exclusivity: 60 days. Escrow of 10% held for 18 months. "
    "Governed by the laws of Delaware.\n"
    "This offer is subject to due diligence and conditional upon board approval.\n"
)


def test_extracts_core_fields() -> None:
    fields = extract_term_sheet_fields(SAMPLE)
    assert "Apex Capital" in fields["buyer_name"]
    assert fields["price"] == "$100m"
    assert fields["currency"] == "USD"
    assert fields["structure"] == "Share"
    assert fields["consideration"] == "Cash"
    assert fields["exclusivity_days"] == "60 days"
    assert "10%" in fields["escrow"]
    assert fields["governing_law"] == "Delaware"
    assert fields["conditions"] == "2"


def test_reads_real_values_not_hardcoded() -> None:
    # A different doc yields different values (proves it reads the text).
    other = "Purchaser: Orion Partners offers £250m. 90-day exclusivity. Asset purchase."
    fields = extract_term_sheet_fields(other)
    assert "Orion Partners" in fields["buyer_name"]
    assert "250" in fields["price"]
    assert fields["currency"] == "GBP"
    assert fields["structure"] == "Asset"
    assert fields["exclusivity_days"] == "90 days"


def test_missing_fields_omitted() -> None:
    fields = extract_term_sheet_fields("A short note with no deal terms at all.")
    assert "price" not in fields
    assert "buyer_name" not in fields
