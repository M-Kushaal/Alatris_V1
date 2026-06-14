"""Session-token endpoint — the v1 single-tenant login stand-in.

Mints a short-lived JWT scoped to the default workspace so the web app can call the
JWT-protected ``/v1`` API. Gated by ``APP_PASSWORD`` when set (required in any deploy);
open only when ``APP_PASSWORD`` is empty (local dev). This router is intentionally
JWT-exempt (no ``get_current_principal`` dependency) — it's how a token is obtained.
A real multi-user login flow (credential exchange) is future work.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from alatris.core.auth import issue_token
from alatris.core.config import get_settings
from alatris.core.problems import ProblemException
from alatris.models.base import DEFAULT_WORKSPACE_ID

router = APIRouter(prefix="/v1/auth", tags=["auth"])

_SESSION_TTL_SECONDS = 8 * 3600


class SessionRequest(BaseModel):
    password: str = ""


class SessionResponse(BaseModel):
    token: str
    expires_in: int


@router.post("/session", response_model=SessionResponse)
async def create_session(body: SessionRequest) -> SessionResponse:
    """Issue a session token for the default workspace (gated by APP_PASSWORD)."""
    settings = get_settings()
    if settings.app_password and body.password != settings.app_password:
        raise ProblemException(
            status=401, title="Not authenticated", detail="Invalid session password."
        )
    token = issue_token("web", DEFAULT_WORKSPACE_ID, expires_in=_SESSION_TTL_SECONDS)
    return SessionResponse(token=token, expires_in=_SESSION_TTL_SECONDS)
