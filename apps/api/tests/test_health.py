"""Tests for the health and readiness endpoints."""

from __future__ import annotations

from httpx import AsyncClient


async def test_healthz_ok(client: AsyncClient) -> None:
    """/healthz reports ok with db+redis ok, qdrant skipped (memory), neo4j disabled."""
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "status": "ok",
        "db": "ok",
        "redis": "ok",
        "qdrant": "skipped",
        "neo4j": "disabled",
    }


async def test_readyz_ready(client: AsyncClient) -> None:
    """/readyz returns 200 ready when Postgres, Redis, and Qdrant are reachable."""
    resp = await client.get("/readyz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"db": "ok", "redis": "ok", "qdrant": "skipped"}


async def test_readyz_not_ready_when_redis_down(
    session_factory: object,
) -> None:
    """/readyz returns 503 not_ready when a required store is unreachable."""
    import json

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from alatris.routers.health import readyz

    factory: async_sessionmaker = session_factory  # type: ignore[assignment]
    async with factory() as session:
        resp = await readyz(session=session, redis_ok=False)
    assert resp.status_code == 503
    body = json.loads(resp.body)
    assert body["status"] == "not_ready"
    assert body["checks"]["redis"] == "error"
