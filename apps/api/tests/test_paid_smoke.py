"""Paid-mode smoke test (Workstream I): one real call per route.

NEVER runs in default CI — the whole module is skipped unless GATEWAY_MODE != mock.
Run it explicitly against real providers:

    GATEWAY_MODE=paid EMBEDDING_DIM=1536 OPENAI_API_KEY=... GOOGLE_API_KEY=... \
        uv run pytest tests/test_paid_smoke.py -m paid
"""

from __future__ import annotations

import pytest

from alatris.core.config import get_settings
from alatris.core.gateway import Gateway, Route

pytestmark = [
    pytest.mark.paid,
    pytest.mark.skipif(
        get_settings().gateway_mode == "mock",
        reason="paid smoke test: set GATEWAY_MODE=paid + real keys to run",
    ),
]


def test_completion_routes_return_text() -> None:
    gateway = Gateway()
    for route in (Route.CLASSIFY, Route.EXTRACT, Route.RESOLVE, Route.STRUCTURED):
        out = gateway.complete(route, "You are a terse test assistant.", "Reply with one word.")
        assert isinstance(out, str) and out.strip(), f"empty completion for {route}"


def test_completion_json_parses() -> None:
    gateway = Gateway()
    data = gateway.complete_json(
        Route.CLASSIFY, "Return a small JSON object.", 'Echo this as JSON: {"ok": true}'
    )
    assert isinstance(data, (dict, list))


def test_embeddings_have_configured_dim() -> None:
    gateway = Gateway()
    vectors = gateway.embed(["a short sentence about a company"])
    assert len(vectors) == 1
    assert len(vectors[0]) == get_settings().embedding_dim


def test_rerank_returns_ordered_indices() -> None:
    gateway = Gateway()
    order = gateway.rerank("which text is about cats?", ["a dog barks", "a cat meows"], top_n=2)
    assert sorted(order) == [0, 1]


async def test_stream_yields_tokens() -> None:
    gateway = Gateway()
    tokens = [tok async for tok in gateway.stream(Route.ANSWER, "You are a test.", "Say hello.")]
    assert "".join(tokens).strip()
