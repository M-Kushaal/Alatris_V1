"""Authentication / authorization.

Real JWT (HS256) bearer-token auth signed with ``settings.jwt_secret``. The token
carries the subject (``sub``) and workspace (``wid``); :func:`get_current_principal`
verifies it on every ``/v1`` data route, and :func:`require_deal_access` enforces
that the principal's workspace owns the deal being accessed.

HS256 is implemented on the stdlib (hmac/hashlib/base64) so no extra dependency is
needed. ``issue_token`` mints tokens for tests and operational tooling; a real
login flow (credential exchange) is out of scope here.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.problems import ProblemException
from alatris.models.entity import Entity

_ALG = "HS256"
_DEFAULT_TTL_SECONDS = 3600


@dataclass(frozen=True)
class Principal:
    """An authenticated principal, populated from a verified JWT."""

    subject: str
    workspace_id: uuid.UUID


# -- HS256 JWT (stdlib) -------------------------------------------------------


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _sign(signing_input: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return _b64url_encode(digest)


def issue_token(
    subject: str,
    workspace_id: str | uuid.UUID,
    *,
    expires_in: int = _DEFAULT_TTL_SECONDS,
    secret: str | None = None,
) -> str:
    """Mint a signed HS256 token for ``subject`` scoped to ``workspace_id``."""
    secret = secret if secret is not None else get_settings().jwt_secret
    now = int(time.time())
    header = {"alg": _ALG, "typ": "JWT"}
    payload = {
        "sub": str(subject),
        "wid": str(workspace_id),
        "iat": now,
        "exp": now + expires_in,
    }
    seg_h = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    seg_p = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{seg_h}.{seg_p}".encode("ascii")
    return f"{seg_h}.{seg_p}.{_sign(signing_input, secret)}"


def _unauthorized(detail: str) -> ProblemException:
    return ProblemException(status=401, title="Not authenticated", detail=detail)


def decode_token(token: str, *, secret: str | None = None) -> dict[str, Any]:
    """Verify an HS256 token's signature + expiry and return its claims.

    Raises a 401 :class:`ProblemException` on any malformed, mis-signed, or
    expired token.
    """
    secret = secret if secret is not None else get_settings().jwt_secret
    parts = token.split(".")
    if len(parts) != 3:
        raise _unauthorized("Malformed token.")
    seg_h, seg_p, seg_s = parts
    signing_input = f"{seg_h}.{seg_p}".encode("ascii")
    expected = _sign(signing_input, secret)
    if not hmac.compare_digest(expected, seg_s):
        raise _unauthorized("Invalid token signature.")
    try:
        header = json.loads(_b64url_decode(seg_h))
        payload: dict[str, Any] = json.loads(_b64url_decode(seg_p))
    except (ValueError, TypeError) as exc:
        raise _unauthorized("Undecodable token.") from exc
    if header.get("alg") != _ALG:
        raise _unauthorized("Unsupported token algorithm.")
    exp = payload.get("exp")
    if exp is not None and int(time.time()) >= int(exp):
        raise _unauthorized("Token expired.")
    return payload


# -- Dependencies -------------------------------------------------------------


async def get_current_principal(request: Request) -> Principal:
    """Verify the ``Authorization: Bearer <jwt>`` header and return the principal.

    Applied to every ``/v1`` data route (router-level + per-route dependency).
    Tests override this to inject a fixed principal.
    """
    header = request.headers.get("Authorization", "")
    scheme, _, raw = header.partition(" ")
    token = raw.strip() if scheme.lower() == "bearer" else ""
    if not token:
        # Browser-navigated links (raw-file view, export download) can't set an
        # Authorization header, so also accept the token as a ?token= query param.
        token = request.query_params.get("token", "").strip()
    if not token:
        raise _unauthorized("Missing bearer token.")
    payload = decode_token(token)
    subject = payload.get("sub")
    wid = payload.get("wid")
    if not subject or not wid:
        raise _unauthorized("Token missing subject or workspace.")
    try:
        workspace_id = uuid.UUID(str(wid))
    except ValueError as exc:
        raise _unauthorized("Token workspace is not a valid id.") from exc
    return Principal(subject=str(subject), workspace_id=workspace_id)


async def require_deal_access(session: AsyncSession, principal: Principal, deal_id: str) -> str:
    """Authorize access to a deal and return its id, else 404/403.

    404 when the id is malformed or no such deal exists; 403 when the deal
    belongs to a different workspace than the principal.
    """
    try:
        parsed = uuid.UUID(deal_id)
    except ValueError:
        raise ProblemException(
            status=404, title="Deal not found", detail=f"No deal exists with id {deal_id!r}."
        ) from None
    entity = await session.get(Entity, parsed)
    if entity is None or entity.entity_type != "deal":
        raise ProblemException(
            status=404, title="Deal not found", detail=f"No deal exists with id {deal_id!r}."
        )
    if entity.workspace_id != principal.workspace_id:
        raise ProblemException(
            status=403,
            title="Forbidden",
            detail="You do not have access to this deal.",
        )
    return deal_id


# Convenience alias for router-level enforcement (auth only, no deal scope).
RequirePrincipal = Annotated[Principal, Depends(get_current_principal)]
