"""Google OAuth (direct-connect) — read-only scopes only (Phase 4 §2.5).

Uses raw ``httpx`` (not the google client libs) so every call is mockable with
``httpx.MockTransport`` and CI needs no real Google traffic. All HTTP entrypoints
accept an injectable ``client`` for tests.

Note on refresh tokens: Google does NOT use an ``offline_access`` *scope* (that's
Microsoft). The equivalent is ``access_type=offline`` + ``prompt=consent`` on the
consent URL, which is what we set here so a refresh token is always issued.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

from alatris.core.config import get_settings

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
GMAIL_PROFILE_URI = "https://gmail.googleapis.com/gmail/v1/users/me/profile"

# Read-only scopes ONLY (hard rule). gmail.readonly also grants users.getProfile,
# which we use to learn the connected account's email — no identity scope needed.
SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
)

_TIMEOUT = 30.0


def build_consent_url(state: str) -> str:
    """Build the Google consent URL with read-only scopes + offline access."""
    settings = get_settings()
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",  # issue a refresh token
        "prompt": "consent",  # force refresh-token issuance even on re-consent
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URI}?{urlencode(params)}"


async def _post_token(data: dict[str, str], client: httpx.AsyncClient | None) -> dict[str, Any]:
    """POST to the token endpoint; return the parsed JSON (including any error).

    Does not raise on a 4xx so callers can branch on an ``error`` (e.g. revoked
    refresh tokens return 400 ``invalid_grant``).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.post(TOKEN_URI, data=data)
        try:
            payload = resp.json()
        except ValueError:
            payload = {"error": "non_json_token_response", "status_code": resp.status_code}
        return dict(payload)
    finally:
        if own:
            await client.aclose()


async def exchange_code(code: str, *, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Exchange an authorization code for tokens."""
    settings = get_settings()
    return await _post_token(
        {
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": settings.google_redirect_uri,
            "grant_type": "authorization_code",
        },
        client,
    )


async def refresh_access_token(
    refresh_token: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    """Exchange a refresh token for a fresh access token."""
    settings = get_settings()
    return await _post_token(
        {
            "refresh_token": refresh_token,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "grant_type": "refresh_token",
        },
        client,
    )


async def fetch_account_email(access_token: str, *, client: httpx.AsyncClient | None = None) -> str:
    """Return the connected account's email via Gmail ``users.getProfile``."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            GMAIL_PROFILE_URI, headers={"Authorization": f"Bearer {access_token}"}
        )
        resp.raise_for_status()
        return str(resp.json().get("emailAddress", ""))
    finally:
        if own:
            await client.aclose()
