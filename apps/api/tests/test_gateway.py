"""Tests for the model gateway in mock mode (offline, no keys)."""

from __future__ import annotations

from alatris.core.config import get_settings
from alatris.core.gateway import Gateway, Route, get_gateway


def test_get_gateway_is_mock_without_keys() -> None:
    """In the test env (GATEWAY_MODE=mock) the gateway needs no provider keys."""
    gw = get_gateway()
    assert gw.mode == "mock"


def test_complete_returns_deterministic_text() -> None:
    """complete() returns a canned string per route (route accepts str or enum)."""
    gw = Gateway(mode="mock")
    assert gw.complete("vision", "sys", "user") == "[mock vision]"
    assert gw.complete(Route.ANSWER, "sys", "user") == "[mock answer]"


def test_complete_json_returns_isolated_dict() -> None:
    """complete_json() returns a canned dict; mutation does not leak."""
    gw = Gateway(mode="mock")
    first = gw.complete_json("classify", "sys", "user")
    assert first == {"item_type": "document", "sub_type": "term_sheet", "data_layer": "primary"}
    first["item_type"] = "mutated"
    assert gw.complete_json("classify", "sys", "user")["item_type"] == "document"


def test_embed_is_deterministic_and_sized() -> None:
    """embed() returns unit-norm vectors of the configured dimension, repeatably."""
    gw = Gateway(mode="mock")
    dim = get_settings().embedding_dim
    [vec] = gw.embed(["apex capital term sheet"])
    assert len(vec) == dim
    assert gw.embed(["apex capital term sheet"]) == [vec]
    assert gw.embed([]) == []


def test_rerank_returns_indices_in_range() -> None:
    """rerank() returns at most top_n valid indices (identity order in mock)."""
    gw = Gateway(mode="mock")
    order = gw.rerank("q", ["a", "b", "c"], top_n=2)
    assert order == [0, 1]
    assert gw.rerank("q", [], top_n=5) == []


async def test_stream_yields_tokens() -> None:
    """stream() yields the canned answer as whitespace tokens in mock mode."""
    gw = Gateway(mode="mock")
    chunks = [tok async for tok in gw.stream("answer", "sys", "user")]
    assert "".join(chunks).strip() == "[mock answer]"
