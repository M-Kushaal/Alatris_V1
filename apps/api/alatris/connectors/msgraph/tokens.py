"""Encrypted token storage + refresh-on-demand for Microsoft connections (Phase 4 §2.4).

Tokens are stored Fernet-encrypted in ``connections.encrypted_tokens`` (never
plaintext, never logged). ``get_valid_access_token`` refreshes on demand under a
per-connection single-flight lock (Redis); a revoked/expired refresh token flips
the connection status and pauses sync (raises ``ConnectionRevoked``) instead of
crashing. Mirrors the Google connector's token module.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.msgraph import oauth
from alatris.core.config import get_settings
from alatris.core.crypto import decrypt_token, encrypt_token
from alatris.models.connection import Connection

_log = logging.getLogger("alatris.connectors.msgraph")

_PROVIDER = "msgraph"
# Refresh this many seconds before the real expiry to avoid edge-of-expiry races.
_EXPIRY_SKEW_SECONDS = 120
_LOCK_TTL_SECONDS = 30
# Statuses that mean "stop syncing this connection".
_REVOKE_ERRORS = {"invalid_grant", "unauthorized_client", "interaction_required", "access_denied"}


class ConnectionRevoked(RuntimeError):
    """The connection can no longer be refreshed; status flipped, sync paused."""


@dataclass(frozen=True)
class TokenBundle:
    access_token: str
    refresh_token: str | None
    expiry: datetime | None
    scope: str


def _blob_from_token_response(resp: dict[str, Any]) -> dict[str, Any]:
    expiry: str | None = None
    if resp.get("expires_in") is not None:
        expiry = (datetime.now(UTC) + timedelta(seconds=int(resp["expires_in"]))).isoformat()
    return {
        "access_token": resp.get("access_token", ""),
        "refresh_token": resp.get("refresh_token"),
        "expiry": expiry,
        "scope": resp.get("scope", ""),
    }


def _load_blob(connection: Connection) -> dict[str, Any]:
    if not connection.encrypted_tokens:
        return {}
    blob: dict[str, Any] = json.loads(decrypt_token(connection.encrypted_tokens))
    return blob


def load_tokens(connection: Connection) -> TokenBundle:
    """Decrypt and parse the stored token bundle for a connection."""
    blob = _load_blob(connection)
    expiry = datetime.fromisoformat(blob["expiry"]) if blob.get("expiry") else None
    return TokenBundle(
        access_token=blob.get("access_token", ""),
        refresh_token=blob.get("refresh_token"),
        expiry=expiry,
        scope=blob.get("scope", ""),
    )


async def store_msgraph_connection(
    session: AsyncSession,
    account_email: str,
    token_response: dict[str, Any],
    *,
    scopes: tuple[str, ...],
) -> Connection:
    """Create or update the Microsoft connection row with encrypted tokens."""
    existing = (
        await session.execute(
            select(Connection).where(
                Connection.provider == _PROVIDER, Connection.account_email == account_email
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = Connection(provider=_PROVIDER, account_email=account_email)
        session.add(existing)

    blob = _blob_from_token_response(token_response)
    # On re-connect Microsoft may omit the refresh_token; keep the prior one.
    if not blob.get("refresh_token"):
        blob["refresh_token"] = _load_blob(existing).get("refresh_token")
    existing.encrypted_tokens = encrypt_token(json.dumps(blob))
    existing.scopes = " ".join(scopes)
    existing.status = "active"
    await session.flush()
    return existing


# -- single-flight refresh lock (Redis, best-effort) --------------------------


def _default_redis() -> Any | None:
    try:
        import redis.asyncio as aioredis

        return aioredis.from_url(get_settings().redis_url)
    except Exception:  # noqa: BLE001 - lock is best-effort
        return None


async def _acquire_lock(redis_client: Any | None, connection_id: Any) -> bool:
    client = redis_client if redis_client is not None else _default_redis()
    if client is None:
        return True  # fail open: correctness over dedup
    try:
        return bool(
            await client.set(f"msgraph_refresh:{connection_id}", "1", nx=True, ex=_LOCK_TTL_SECONDS)
        )
    except Exception as exc:  # noqa: BLE001 - fail open
        _log.warning("refresh lock acquire skipped (redis error): %s", exc)
        return True


async def _release_lock(redis_client: Any | None, connection_id: Any) -> None:
    client = redis_client if redis_client is not None else _default_redis()
    if client is None:
        return
    try:
        await client.delete(f"msgraph_refresh:{connection_id}")
    except Exception:  # noqa: BLE001 - best-effort
        pass


async def _flip_status(session: AsyncSession, connection: Connection, status: str) -> None:
    connection.status = status
    await session.flush()


async def get_valid_access_token(
    session: AsyncSession,
    connection: Connection,
    *,
    http_client: Any | None = None,
    redis_client: Any | None = None,
) -> str:
    """Return a non-expired access token, refreshing on demand (single-flight).

    Raises :class:`ConnectionRevoked` (after flipping the connection status) when
    the refresh token is missing or rejected, so callers pause sync gracefully.
    """
    if connection.status != "active":
        raise ConnectionRevoked(f"connection {connection.account_email} is {connection.status}")

    bundle = load_tokens(connection)
    now = datetime.now(UTC)
    if bundle.expiry is not None and bundle.expiry - timedelta(seconds=_EXPIRY_SKEW_SECONDS) > now:
        return bundle.access_token  # still valid

    if not bundle.refresh_token:
        await _flip_status(session, connection, "expired")
        raise ConnectionRevoked(
            f"no refresh token for {connection.account_email}; status -> expired"
        )

    # Single-flight: only one refresh per connection at a time.
    if not await _acquire_lock(redis_client, connection.id):
        # Another worker is refreshing; wait briefly and re-read the row.
        await asyncio.sleep(0.5)
        await session.refresh(connection)
        return load_tokens(connection).access_token

    try:
        resp = await oauth.refresh_access_token(bundle.refresh_token, client=http_client)
        if not resp.get("access_token"):
            error = str(resp.get("error", "unknown"))
            new_status = "revoked" if error in _REVOKE_ERRORS else "expired"
            await _flip_status(session, connection, new_status)
            raise ConnectionRevoked(
                f"refresh failed for {connection.account_email} ({error}); status -> {new_status}"
            )
        blob = _load_blob(connection)
        blob["access_token"] = resp["access_token"]
        if resp.get("refresh_token"):
            blob["refresh_token"] = resp["refresh_token"]
        if resp.get("expires_in") is not None:
            blob["expiry"] = (
                datetime.now(UTC) + timedelta(seconds=int(resp["expires_in"]))
            ).isoformat()
        connection.encrypted_tokens = encrypt_token(json.dumps(blob))
        await session.flush()
        return str(resp["access_token"])
    finally:
        await _release_lock(redis_client, connection.id)
