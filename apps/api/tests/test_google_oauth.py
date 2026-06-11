"""Google connector — OAuth flow + encrypted token storage (Phase 4 step 1).

Google is mocked with httpx.MockTransport so CI makes no real network calls.
Asserts the security invariants: read-only scopes, signed state, tokens encrypted
at rest (never plaintext), and refresh-on-demand flips status instead of crashing.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import fakeredis.aioredis as fakeaioredis
import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.connectors.google import oauth, tokens
from alatris.connectors.google import state as state_mod
from alatris.core.crypto import decrypt_token, encrypt_token
from alatris.models.audit_log import AuditLog
from alatris.models.connection import Connection

# -- state -------------------------------------------------------------------


def test_state_sign_verify_roundtrip() -> None:
    state = state_mod.sign_state(secret="s3cret")
    assert state_mod.verify_state(state, secret="s3cret")


def test_state_rejects_tamper_and_expiry() -> None:
    state = state_mod.sign_state(secret="s3cret")
    assert not state_mod.verify_state(state + "x", secret="s3cret")
    assert not state_mod.verify_state(state, secret="different")
    assert not state_mod.verify_state("not.a.valid.state", secret="s3cret")
    # Expired: ttl of 0 means any positive age fails.
    assert not state_mod.verify_state(state, secret="s3cret", ttl=-1)


# -- consent URL -------------------------------------------------------------


def test_consent_url_is_readonly_offline_with_state() -> None:
    url = oauth.build_consent_url("STATE123")
    assert url.startswith(oauth.AUTH_URI)
    assert "gmail.readonly" in url and "drive.readonly" in url and "calendar.readonly" in url
    assert "access_type=offline" in url
    assert "prompt=consent" in url
    assert "state=STATE123" in url
    # redirect_uri is the registered callback path (url-encoded).
    assert "v1%2Fauth%2Fgoogle%2Fcallback" in url
    # never request a write scope
    assert "gmail.modify" not in url and "drive.file" not in url and ".send" not in url


# -- raw OAuth HTTP (MockTransport) ------------------------------------------


async def test_exchange_code_parses_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == oauth.TOKEN_URI
        return httpx.Response(
            200,
            json={
                "access_token": "at-123",
                "refresh_token": "rt-456",
                "expires_in": 3600,
                "scope": " ".join(oauth.SCOPES),
                "token_type": "Bearer",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resp = await oauth.exchange_code("the-code", client=client)
    assert resp["access_token"] == "at-123"
    assert resp["refresh_token"] == "rt-456"


async def test_fetch_account_email() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer at-123"
        return httpx.Response(200, json={"emailAddress": "banker@gmail.com"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        email = await oauth.fetch_account_email("at-123", client=client)
    assert email == "banker@gmail.com"


# -- routes ------------------------------------------------------------------


async def test_start_redirects_to_consent(client: AsyncClient) -> None:
    resp = await client.get("/v1/auth/google/start", follow_redirects=False)
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith(oauth.AUTH_URI)
    assert "access_type=offline" in location and "gmail.readonly" in location
    # the state embedded in the URL must verify
    state = location.split("state=", 1)[1].split("&", 1)[0]
    assert state_mod.verify_state(state)


async def test_callback_stores_encrypted_connection(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exchange(code: str, *, client: object = None) -> dict[str, object]:
        return {
            "access_token": "SECRET-ACCESS",
            "refresh_token": "SECRET-REFRESH",
            "expires_in": 3600,
            "scope": " ".join(oauth.SCOPES),
        }

    async def fake_email(access_token: str, *, client: object = None) -> str:
        return "banker@gmail.com"

    monkeypatch.setattr(oauth, "exchange_code", fake_exchange)
    monkeypatch.setattr(oauth, "fetch_account_email", fake_email)

    state = state_mod.sign_state()
    resp = await client.get("/v1/auth/google/callback", params={"code": "authcode", "state": state})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "connected"
    assert body["account_email"] == "banker@gmail.com"

    async with session_factory() as session:
        conn = (
            await session.execute(select(Connection).where(Connection.provider == "google"))
        ).scalar_one()
        assert conn.status == "active"
        assert conn.account_email == "banker@gmail.com"
        assert "gmail.readonly" in conn.scopes
        # tokens encrypted at rest — plaintext never appears in the stored bytes.
        assert conn.encrypted_tokens is not None
        assert b"SECRET-ACCESS" not in conn.encrypted_tokens
        assert b"SECRET-REFRESH" not in conn.encrypted_tokens
        # but they decrypt back correctly.
        blob = json.loads(decrypt_token(conn.encrypted_tokens))
        assert blob["access_token"] == "SECRET-ACCESS"
        # connection creation is audited
        audit = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "connection_created")))
            .scalars()
            .all()
        )
        assert any(a.target_id == str(conn.id) for a in audit)


async def test_callback_rejects_tampered_state(client: AsyncClient) -> None:
    resp = await client.get(
        "/v1/auth/google/callback", params={"code": "authcode", "state": "forged.state"}
    )
    assert resp.status_code == 400


# -- refresh-on-demand -------------------------------------------------------


def _connection_with_tokens(
    *, access: str, refresh: str | None, expiry: datetime | None
) -> Connection:
    blob = {
        "access_token": access,
        "refresh_token": refresh,
        "expiry": expiry.isoformat() if expiry else None,
        "scope": " ".join(oauth.SCOPES),
    }
    conn = Connection(provider="google", account_email="banker@gmail.com")
    conn.encrypted_tokens = encrypt_token(json.dumps(blob))
    conn.scopes = " ".join(oauth.SCOPES)
    conn.status = "active"
    return conn


async def test_valid_token_returned_without_refresh(
    session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_a: object, **_k: object) -> dict[str, object]:
        raise AssertionError("refresh must not be called when the token is still valid")

    monkeypatch.setattr(oauth, "refresh_access_token", boom)
    async with session_factory() as session:
        conn = _connection_with_tokens(
            access="still-good", refresh="rt", expiry=datetime.now(UTC) + timedelta(hours=1)
        )
        session.add(conn)
        await session.flush()
        token = await tokens.get_valid_access_token(
            session, conn, redis_client=fakeaioredis.FakeRedis()
        )
    assert token == "still-good"


async def test_expired_token_refreshes(
    session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_refresh(refresh_token: str, *, client: object = None) -> dict[str, object]:
        assert refresh_token == "rt"
        return {"access_token": "fresh-access", "expires_in": 3600}

    monkeypatch.setattr(oauth, "refresh_access_token", fake_refresh)
    async with session_factory() as session:
        conn = _connection_with_tokens(
            access="stale", refresh="rt", expiry=datetime.now(UTC) - timedelta(minutes=5)
        )
        session.add(conn)
        await session.flush()
        token = await tokens.get_valid_access_token(
            session, conn, redis_client=fakeaioredis.FakeRedis()
        )
        assert token == "fresh-access"
        assert tokens.load_tokens(conn).access_token == "fresh-access"


async def test_revoked_refresh_flips_status(
    session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_refresh(refresh_token: str, *, client: object = None) -> dict[str, object]:
        return {"error": "invalid_grant"}

    monkeypatch.setattr(oauth, "refresh_access_token", fake_refresh)
    async with session_factory() as session:
        conn = _connection_with_tokens(
            access="stale", refresh="rt", expiry=datetime.now(UTC) - timedelta(minutes=5)
        )
        session.add(conn)
        await session.flush()
        with pytest.raises(tokens.ConnectionRevoked):
            await tokens.get_valid_access_token(
                session, conn, redis_client=fakeaioredis.FakeRedis()
            )
        assert conn.status == "revoked"


async def test_reconnect_keeps_prior_refresh_token(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        first = await tokens.store_google_connection(
            session,
            "banker@gmail.com",
            {"access_token": "a1", "refresh_token": "rt-original", "expires_in": 3600},
            scopes=oauth.SCOPES,
        )
        await session.flush()
        # Re-consent without a refresh_token (Google often omits it) keeps the old one.
        await tokens.store_google_connection(
            session,
            "banker@gmail.com",
            {"access_token": "a2", "expires_in": 3600},
            scopes=oauth.SCOPES,
        )
        await session.refresh(first)
        assert tokens.load_tokens(first).refresh_token == "rt-original"
