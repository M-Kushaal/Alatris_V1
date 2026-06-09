"""Tests for the model gateway in mock mode (offline, no keys)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from alatris.core.config import get_settings
from alatris.core.gateway import Gateway, Route, get_gateway
from alatris.core.gateway_config import (
    GatewayConfigError,
    build_route_config,
    validate_gateway_config,
)


def _paid_settings(**overrides: object) -> SimpleNamespace:
    """A minimal settings stub that satisfies a valid paid-mode config."""
    base: dict[str, object] = {
        "gateway_mode": "paid",
        "openai_api_key": "sk-test",
        "google_api_key": "g-test",
        "deepseek_api_key": "ds-test",
        "embedding_dim": 1536,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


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


# -- Workstream A: env-driven config + fail-fast validation -------------------


def test_validate_is_noop_in_mock() -> None:
    """Mock mode never validates keys/dim (CI has neither)."""
    validate_gateway_config(
        _paid_settings(gateway_mode="mock", openai_api_key=None, embedding_dim=8)
    )  # no raise


def test_validate_reports_missing_keys() -> None:
    """Paid mode names every missing provider key at once.

    Uses an explicit multi-provider config so the assertion doesn't depend on the
    ambient default route config (which env overrides can change).
    """
    cfg = build_route_config()
    cfg[Route.ANSWER] = {**cfg[Route.ANSWER], "provider": "openai", "model": "m"}
    cfg[Route.CLASSIFY] = {**cfg[Route.CLASSIFY], "provider": "gemini", "model": "m"}
    with pytest.raises(GatewayConfigError) as exc:
        validate_gateway_config(_paid_settings(openai_api_key=None, google_api_key=None), cfg)
    msg = str(exc.value)
    assert "OPENAI_API_KEY" in msg
    assert "GOOGLE_API_KEY" in msg


def test_validate_rejects_mock_embedding_dim() -> None:
    """Paid mode refuses the mock embedding dimension (would corrupt search)."""
    with pytest.raises(GatewayConfigError, match="EMBEDDING_DIM"):
        validate_gateway_config(_paid_settings(embedding_dim=8))


def test_validate_reports_invalid_provider_and_route() -> None:
    """A bad provider names the exact route and value."""
    cfg = build_route_config()
    cfg[Route.ANSWER] = {**cfg[Route.ANSWER], "provider": "bogus"}
    with pytest.raises(GatewayConfigError) as exc:
        validate_gateway_config(_paid_settings(), cfg)
    msg = str(exc.value)
    assert "answer" in msg
    assert "bogus" in msg


def test_validate_reports_empty_model_id() -> None:
    """An empty model id is caught and names the route to set."""
    cfg = build_route_config()
    cfg[Route.STRUCTURED] = {**cfg[Route.STRUCTURED], "model": ""}
    with pytest.raises(GatewayConfigError) as exc:
        validate_gateway_config(_paid_settings(), cfg)
    assert "structured" in str(exc.value)


def test_env_override_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """ROUTE_<ROUTE>_* env vars override the defaults table."""
    monkeypatch.setenv("ROUTE_ANSWER_PROVIDER", "openai")
    monkeypatch.setenv("ROUTE_ANSWER_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("ROUTE_ANSWER_MAX_TOKENS", "1234")
    monkeypatch.setenv("ROUTE_ANSWER_TEMPERATURE", "0.5")
    cfg = build_route_config()
    assert cfg[Route.ANSWER]["model"] == "gpt-4o-mini"
    assert cfg[Route.ANSWER]["max_tokens"] == 1234
    assert cfg[Route.ANSWER]["temperature"] == 0.5


def test_bad_numeric_env_fails_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-numeric max_tokens override is rejected with a clear error."""
    monkeypatch.setenv("ROUTE_ANSWER_MAX_TOKENS", "not-a-number")
    with pytest.raises(GatewayConfigError, match="ROUTE_ANSWER_MAX_TOKENS"):
        build_route_config()
