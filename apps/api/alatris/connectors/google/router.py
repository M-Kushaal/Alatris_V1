"""Google OAuth routes (direct-connect): consent start + callback (Phase 4 §2.2).

``GET /v1/auth/google/start``    -> 302 redirect to Google's consent screen.
``GET /v1/auth/google/callback`` -> verify state, exchange code, store the tokens
                                    encrypted, return the connected account.

These are pre-auth, browser-facing endpoints — they must NOT require a bearer JWT.
(When this branch rebases onto the hardening branch's router-level auth, keep this
router exempt, like /healthz and the verified webhooks.) Tokens are never logged.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.connectors.google import oauth, tokens
from alatris.connectors.google import state as state_mod
from alatris.core.db import get_session
from alatris.core.problems import ProblemException
from alatris.services.audit import write_audit

router = APIRouter(prefix="/v1/auth/google", tags=["auth"])


@router.get("/start")
async def google_start() -> RedirectResponse:
    """Redirect the browser to Google's consent screen with a signed state."""
    consent_url = oauth.build_consent_url(state_mod.sign_state())
    return RedirectResponse(consent_url, status_code=302)


@router.get("/callback")
async def google_callback(
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
) -> JSONResponse:
    """Exchange the authorization code and store encrypted tokens for the account."""
    if error:
        raise ProblemException(status=400, title="OAuth error", detail=f"Google returned: {error}")
    if not code or not state:
        raise ProblemException(status=400, title="Bad request", detail="Missing code or state.")
    if not state_mod.verify_state(state):
        raise ProblemException(
            status=400, title="Invalid state", detail="State verification failed or expired."
        )

    token_response: dict[str, Any] = await oauth.exchange_code(code)
    if not token_response.get("access_token"):
        raise ProblemException(
            status=400,
            title="Token exchange failed",
            detail=f"Google rejected the code: {token_response.get('error', 'unknown')}",
        )

    account_email = await oauth.fetch_account_email(token_response["access_token"])
    connection = await tokens.store_google_connection(
        session, account_email, token_response, scopes=oauth.SCOPES
    )
    await write_audit(
        session,
        actor="oauth",
        action="connection_created",
        target_type="connection",
        target_id=str(connection.id),
        detail={"provider": "google", "account_email": account_email},
    )
    return JSONResponse(
        {
            "status": "connected",
            "provider": "google",
            "account_email": account_email,
            "connection_id": str(connection.id),
            "scopes": connection.scopes,
        }
    )
