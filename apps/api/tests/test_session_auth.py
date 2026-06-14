"""Session token endpoint + the ?token= query-param auth path (web→API auth)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from starlette.requests import Request

from alatris.core.auth import get_current_principal, issue_token
from alatris.core.problems import ProblemException
from alatris.models.base import DEFAULT_WORKSPACE_ID
from alatris.routers import session as session_module


async def test_session_open_when_no_password(client: AsyncClient) -> None:
    resp = await client.post("/v1/auth/session", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token"] and body["expires_in"] > 0


async def test_session_requires_password_when_set(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        session_module, "get_settings", lambda: SimpleNamespace(app_password="s3cret")
    )
    assert (await client.post("/v1/auth/session", json={})).status_code == 401
    assert (await client.post("/v1/auth/session", json={"password": "wrong"})).status_code == 401
    ok = await client.post("/v1/auth/session", json={"password": "s3cret"})
    assert ok.status_code == 200 and ok.json()["token"]


def _request(
    query_string: bytes = b"", headers: list[tuple[bytes, bytes]] | None = None
) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": headers or [],
            "query_string": query_string,
        }
    )


async def test_token_accepted_via_header_or_query() -> None:
    token = issue_token("web", DEFAULT_WORKSPACE_ID)

    via_header = await get_current_principal(
        _request(headers=[(b"authorization", f"Bearer {token}".encode())])
    )
    assert via_header.subject == "web"
    assert str(via_header.workspace_id) == str(DEFAULT_WORKSPACE_ID)

    # Browser-navigated links (raw/export) pass the token as ?token=.
    via_query = await get_current_principal(_request(query_string=f"token={token}".encode()))
    assert str(via_query.workspace_id) == str(DEFAULT_WORKSPACE_ID)

    with pytest.raises(ProblemException):
        await get_current_principal(_request())
