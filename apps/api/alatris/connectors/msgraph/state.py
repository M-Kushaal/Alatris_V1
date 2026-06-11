"""Signed-nonce OAuth ``state`` (CSRF protection) for the Microsoft connector.

A random nonce + issue time, HMAC-signed with ``JWT_SECRET`` — self-verifying (no
server-side storage), short-TTL single-use, tamper-evident. Mirrors the Google
connector's state module so the two connectors stay independent.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from alatris.core.config import get_settings

_TTL_SECONDS = 600  # 10 minutes between /start and /callback


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _sign(payload_b64: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64e(digest)


def sign_state(*, secret: str | None = None) -> str:
    """Mint a signed state token ``<payload_b64>.<signature>``."""
    secret = secret if secret is not None else get_settings().jwt_secret
    payload = {"n": secrets.token_urlsafe(16), "t": int(time.time())}
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{payload_b64}.{_sign(payload_b64, secret)}"


def verify_state(state: str, *, secret: str | None = None, ttl: int = _TTL_SECONDS) -> bool:
    """Return True if ``state`` is correctly signed and within the TTL."""
    secret = secret if secret is not None else get_settings().jwt_secret
    parts = state.split(".")
    if len(parts) != 2:
        return False
    payload_b64, signature = parts
    if not hmac.compare_digest(_sign(payload_b64, secret), signature):
        return False
    try:
        payload = json.loads(_b64d(payload_b64))
    except (ValueError, TypeError):
        return False
    issued = payload.get("t")
    return isinstance(issued, int) and 0 <= (int(time.time()) - issued) <= ttl
