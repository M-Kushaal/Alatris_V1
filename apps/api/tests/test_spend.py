"""Spend protection tests (Workstream E): pricing, ceiling, rate limit, snapshot."""

from __future__ import annotations

import fakeredis
import pytest
from httpx import AsyncClient

from alatris.core.spend import (
    BudgetExceededError,
    RateLimitExceeded,
    SpendTracker,
    estimate_cost,
)


def _tracker(*, ceiling: float = 0.0, rpm: int = 0) -> SpendTracker:
    return SpendTracker(fakeredis.FakeStrictRedis(), daily_ceiling_usd=ceiling, rpm_default=rpm)


def test_estimate_cost_uses_per_million_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_MODEL_PRICE_INPUT", "1.0")
    monkeypatch.setenv("DEFAULT_MODEL_PRICE_OUTPUT", "2.0")
    assert estimate_cost("any-model", 1_000_000, 0) == pytest.approx(1.0)
    assert estimate_cost("any-model", 0, 1_000_000) == pytest.approx(2.0)


def test_per_model_price_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_PRICE_GPT_5_MINI_INPUT", "9.0")
    assert estimate_cost("gpt-5-mini", 1_000_000, 0) == pytest.approx(9.0)


def test_daily_ceiling_refuses_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_MODEL_PRICE_INPUT", "1.0")
    tracker = _tracker(ceiling=0.5)
    tracker.enforce("answer")  # under ceiling -> allowed
    tracker.record("answer", "m", 1_000_000, 0)  # spend $1, over the $0.50 ceiling
    assert tracker.today_spend() == pytest.approx(1.0)
    with pytest.raises(BudgetExceededError, match="ceiling"):
        tracker.enforce("answer")


def test_rate_limit_refuses_excess(monkeypatch: pytest.MonkeyPatch) -> None:
    # Freeze the clock so the 3 calls can't straddle a minute-window rollover.
    monkeypatch.setattr("alatris.core.spend.time.time", lambda: 1_000_000.0)
    tracker = _tracker(rpm=2)
    tracker.enforce("classify")
    tracker.enforce("classify")
    with pytest.raises(RateLimitExceeded):
        tracker.enforce("classify")


def test_per_route_rpm_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alatris.core.spend.time.time", lambda: 1_000_000.0)
    monkeypatch.setenv("ROUTE_EXTRACT_RPM", "1")
    tracker = _tracker(rpm=100)
    tracker.enforce("extract")
    with pytest.raises(RateLimitExceeded):
        tracker.enforce("extract")


def test_disabled_without_redis() -> None:
    tracker = SpendTracker(None, daily_ceiling_usd=0.01, rpm_default=1)
    tracker.enforce("answer")  # no-op
    tracker.enforce("answer")  # no-op (no rate limit without redis)
    cost = tracker.record("answer", "m", 10_000_000, 0)
    assert cost > 0  # still returns an estimate
    assert tracker.today_spend() == 0.0  # but nothing is stored
    assert tracker.enabled is False


def test_snapshot_reports_spend_and_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_MODEL_PRICE_INPUT", "1.0")
    tracker = _tracker(ceiling=10.0)
    tracker.record("answer", "m", 1_000_000, 0)
    tracker.record("classify", "m", 0, 0)
    snap = tracker.snapshot()
    assert snap["spend_usd"] == pytest.approx(1.0)
    assert snap["daily_ceiling_usd"] == 10.0
    assert snap["route_counts"] == {"answer": 1, "classify": 1}
    assert snap["enabled"] is True


async def test_admin_spend_endpoint(client: AsyncClient) -> None:
    """GET /v1/admin/spend returns the spend snapshot (disabled in mock mode)."""
    resp = await client.get("/v1/admin/spend")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {"date", "spend_usd", "daily_ceiling_usd", "enabled", "route_counts"}
    assert body["enabled"] is False  # mock mode -> no redis-backed tracking
