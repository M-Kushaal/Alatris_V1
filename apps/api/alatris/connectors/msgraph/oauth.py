"""Microsoft identity (Azure AD v2.0) OAuth — read-only scopes only (Phase 4 §2.4).

Uses raw ``httpx`` (not MSAL) so every call is mockable with ``httpx.MockTransport``
and CI needs no real Microsoft traffic. All HTTP entrypoints accept an injectable
``client`` for tests.

Note on refresh tokens: Microsoft issues a refresh token when the ``offline_access``
*scope* is requested (the real thing here, unlike Google's ``access_type=offline``).
The authority is tenant-scoped (``MSGRAPH_TENANT``; default ``common``).
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

import httpx

from alatris.core.config import get_settings

_log = logging.getLogger("alatris.connectors.msgraph.oauth")

GRAPH_ME_URI = "https://graph.microsoft.com/v1.0/me"

# Read-only scopes ONLY (hard rule). offline_access yields the refresh token;
# Mail.Read / Files.Read.All / Calendars.Read / OnlineMeetingTranscript.Read.All
# cover mail, OneDrive/SharePoint files, calendar, and Teams transcripts. openid/
# profile/email + User.Read let us read the connected account's own profile (/me);
# work/school tenants auto-grant User.Read but personal accounts need it requested.
SCOPES: tuple[str, ...] = (
    "offline_access",
    "openid",
    "profile",
    "email",
    "User.Read",
    "Mail.Read",
    "Files.Read.All",
    "Calendars.Read",
    "OnlineMeetingTranscript.Read.All",
)

_TIMEOUT = 30.0

# Scopes only a work/school tenant can grant; dropped for personal-account connects.
_WORK_SCHOOL_ONLY_SCOPES = frozenset({"OnlineMeetingTranscript.Read.All"})


def requested_scopes() -> tuple[str, ...]:
    """The scopes to actually request — drops work/school-only scopes for personal accounts.

    A personal Microsoft account can't grant ``OnlineMeetingTranscript.Read.All``, and
    requesting an ungrantable scope fails the whole consent. ``MSGRAPH_DROP_TRANSCRIPT_SCOPE``
    removes it so a personal-account connect (mail + OneDrive) still succeeds.
    """
    if get_settings().msgraph_drop_transcript_scope:
        return tuple(s for s in SCOPES if s not in _WORK_SCHOOL_ONLY_SCOPES)
    return SCOPES


def _authority() -> str:
    return f"https://login.microsoftonline.com/{get_settings().msgraph_tenant}/oauth2/v2.0"


def authorize_uri() -> str:
    return f"{_authority()}/authorize"


def token_uri() -> str:
    return f"{_authority()}/token"


def build_consent_url(state: str) -> str:
    """Build the MS identity consent URL with read-only scopes + offline_access."""
    settings = get_settings()
    params = {
        "client_id": settings.msgraph_client_id,
        "redirect_uri": settings.msgraph_redirect_uri,
        "response_type": "code",
        "response_mode": "query",
        "scope": " ".join(requested_scopes()),
        "state": state,
    }
    return f"{authorize_uri()}?{urlencode(params)}"


async def _post_token(data: dict[str, str], client: httpx.AsyncClient | None) -> dict[str, Any]:
    """POST to the token endpoint; return parsed JSON (including any error).

    Does not raise on a 4xx so callers can branch on an ``error`` (e.g. a revoked
    refresh token returns 400 ``invalid_grant``).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.post(token_uri(), data=data)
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
            "client_id": settings.msgraph_client_id,
            "client_secret": settings.msgraph_client_secret,
            "redirect_uri": settings.msgraph_redirect_uri,
            "grant_type": "authorization_code",
            "scope": " ".join(requested_scopes()),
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
            "client_id": settings.msgraph_client_id,
            "client_secret": settings.msgraph_client_secret,
            "grant_type": "refresh_token",
            "scope": " ".join(requested_scopes()),
        },
        client,
    )


async def fetch_account_email(access_token: str, *, client: httpx.AsyncClient | None = None) -> str:
    """Return the connected account's address via Graph ``/me`` (mail or UPN)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            GRAPH_ME_URI,
            headers={"Authorization": f"Bearer {access_token}"},
            params={"$select": "mail,userPrincipalName"},
        )
        if resp.status_code >= 400:
            _log.warning("Graph /me failed: %s %s", resp.status_code, resp.text[:300])
        resp.raise_for_status()
        data = resp.json()
        return str(data.get("mail") or data.get("userPrincipalName") or "")
    finally:
        if own:
            await client.aclose()
