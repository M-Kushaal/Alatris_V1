"""Observability tests (Workstream H): JSON logs, LLM trace, request-id header."""

from __future__ import annotations

import json
import logging

from httpx import AsyncClient

from alatris.core.obs import JsonFormatter, log_llm_call, request_id_var


def test_json_formatter_emits_json_with_request_id() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord("t", logging.INFO, "f.py", 1, "hello %s", ("world",), None)
    token = request_id_var.set("rid-123")
    try:
        out = json.loads(formatter.format(record))
    finally:
        request_id_var.reset(token)
    assert out["msg"] == "hello world"
    assert out["level"] == "INFO"
    assert out["request_id"] == "rid-123"


def test_log_llm_call_emits_structured_trace(caplog) -> None:  # noqa: ANN001
    with caplog.at_level(logging.INFO, logger="alatris.llm"):
        log_llm_call(
            route="answer",
            provider="openai",
            model="gpt-x",
            prompt_tokens=10,
            completion_tokens=5,
            cost_usd=0.0012,
            latency_ms=42,
        )
    traces = [r for r in caplog.records if getattr(r, "event", None) == "llm_call"]
    assert traces
    rec = traces[0]
    assert rec.route == "answer"
    assert rec.provider == "openai"
    assert rec.model == "gpt-x"
    assert rec.prompt_tokens == 10
    assert rec.completion_tokens == 5
    assert rec.latency_ms == 42
    assert rec.ok is True


async def test_response_carries_request_id_header(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.headers.get("X-Request-ID")


async def test_request_id_is_propagated_from_header(client: AsyncClient) -> None:
    resp = await client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert resp.headers.get("X-Request-ID") == "abc-123"
