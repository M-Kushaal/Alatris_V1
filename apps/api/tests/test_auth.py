"""Auth tests (Workstream D): token verification + deal-level access control.

These exercise the real :func:`get_current_principal` (no principal override), so
they prove that unauthenticated and cross-workspace requests are rejected.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.core.auth import decode_token, issue_token
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.main import create_app
from alatris.models.base import DEFAULT_WORKSPACE_ID
from alatris.models.entity import Entity
from alatris.routers.health import check_redis


@pytest_asyncio.fixture
async def auth_client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    """A client with DB/redis overridden but REAL auth (no principal override)."""
    app = create_app()

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[check_redis] = lambda: True
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def test_token_roundtrip() -> None:
    token = issue_token("alice", DEFAULT_WORKSPACE_ID, secret="s3cret")
    claims = decode_token(token, secret="s3cret")
    assert claims["sub"] == "alice"
    assert claims["wid"] == str(DEFAULT_WORKSPACE_ID)


def test_decode_rejects_tampered_or_wrong_secret() -> None:
    token = issue_token("alice", DEFAULT_WORKSPACE_ID, secret="s3cret")
    with pytest.raises(ProblemException):
        decode_token(token + "tampered", secret="s3cret")
    with pytest.raises(ProblemException):
        decode_token(token, secret="different-secret")


async def test_unauthenticated_request_rejected(auth_client: AsyncClient) -> None:
    """No bearer token -> 401 on a /v1 data route."""
    resp = await auth_client.get("/v1/deals")
    assert resp.status_code == 401


async def test_valid_token_allows_access(auth_client: AsyncClient) -> None:
    """A valid token for the workspace is accepted."""
    token = issue_token("alice", DEFAULT_WORKSPACE_ID)
    resp = await auth_client.get("/v1/deals", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


async def test_cross_workspace_access_forbidden(
    auth_client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """A token for a different workspace cannot read another workspace's deal."""
    async with session_factory() as session:
        deal = Entity(
            entity_type="deal",
            name="Project Atlas",
            status="confirmed",
            entity_metadata={},
        )
        session.add(deal)
        await session.commit()
        deal_id = str(deal.id)

    other_workspace = uuid.uuid4()
    token = issue_token("mallory", other_workspace)
    resp = await auth_client.get(
        f"/v1/deals/{deal_id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403
