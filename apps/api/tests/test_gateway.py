"""Tests for the model gateway in mock mode."""

from __future__ import annotations

import pytest

from alatris.core.gateway import ROUTES, Gateway


def test_mock_classify_is_deterministic() -> None:
    """The classify route returns its canned payload, repeatably."""
    gw = Gateway(mode="mock")
    first = gw.complete("classify", [{"role": "user", "content": "hi"}])
    second = gw.complete("classify", [{"role": "user", "content": "hi"}])
    assert first == {"item_type": "document", "sub_type": "term_sheet", "data_layer": "primary"}
    assert first == second


def test_mock_answer_and_embed() -> None:
    """answer and embed routes return their documented canned shapes."""
    gw = Gateway(mode="mock")
    assert gw.complete("answer", []) == {"text": "[mock answer]", "citations": []}
    assert gw.complete("embed", []) == {"embedding": [0.0] * 8}


def test_mock_responses_are_isolated_copies() -> None:
    """Mutating a returned dict does not affect later calls."""
    gw = Gateway(mode="mock")
    result = gw.complete("answer", [])
    result["text"] = "mutated"
    assert gw.complete("answer", [])["text"] == "[mock answer]"


def test_all_routes_return_dicts_in_mock_mode() -> None:
    """Every declared route yields a dict in mock mode (no network)."""
    gw = Gateway(mode="mock")
    for route in ROUTES:
        assert isinstance(gw.complete(route, []), dict)


def test_free_mode_not_implemented() -> None:
    """free mode raises NotImplementedError in Phase 0."""
    gw = Gateway(mode="free")
    with pytest.raises(NotImplementedError):
        gw.complete("classify", [])


def test_paid_mode_not_implemented() -> None:
    """paid mode raises NotImplementedError in Phase 0."""
    gw = Gateway(mode="paid")
    with pytest.raises(NotImplementedError):
        gw.complete("classify", [])
