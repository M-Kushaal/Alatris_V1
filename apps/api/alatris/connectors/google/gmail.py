"""Gmail REST client (read-only) — thread resolve + raw fetch (Phase 4 §2.5).

Raw ``httpx`` so it's mockable with ``httpx.MockTransport``. ``format=raw`` returns
each message as base64url RFC822, which we decode and feed straight into the
existing MIME parser + ingest path (no parallel pipeline).
"""

from __future__ import annotations

import base64
from typing import Any

import httpx

GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
_TIMEOUT = 30.0


def _auth(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def _get(
    url: str, access_token: str, params: dict[str, str], client: httpx.AsyncClient | None
) -> dict[str, Any]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(url, headers=_auth(access_token), params=params)
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if own:
            await client.aclose()


async def resolve_thread_id(
    access_token: str, rfc822_message_id: str, *, client: httpx.AsyncClient | None = None
) -> str | None:
    """Resolve an RFC822 Message-ID to its Gmail threadId via search."""
    # Gmail's rfc822msgid operator matches the angle-bracket id without the brackets.
    query = rfc822_message_id.strip().strip("<>")
    data = await _get(f"{GMAIL_BASE}/messages", access_token, {"q": f"rfc822msgid:{query}"}, client)
    messages = data.get("messages") or []
    if not messages:
        return None
    return str(messages[0].get("threadId") or "") or None


def _decode_raw(raw_b64: str) -> bytes:
    """Decode Gmail's base64url ``raw`` field to RFC822 bytes (tolerates missing pad)."""
    return base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))


async def get_thread_raw_messages(
    access_token: str, thread_id: str, *, client: httpx.AsyncClient | None = None
) -> list[bytes]:
    """Return every message in a thread as raw RFC822 bytes (in thread order).

    ``threads.get`` does NOT support ``format=raw`` — only ``messages.get`` does —
    so we list the thread's message ids (``format=minimal``) then fetch each
    message's raw MIME. The HTTP client is reused across the calls.
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        thread = await _get(
            f"{GMAIL_BASE}/threads/{thread_id}", access_token, {"format": "minimal"}, client
        )
        message_ids = [str(m["id"]) for m in (thread.get("messages") or []) if m.get("id")]
        out: list[bytes] = []
        for message_id in message_ids:
            data = await _get(
                f"{GMAIL_BASE}/messages/{message_id}", access_token, {"format": "raw"}, client
            )
            raw = data.get("raw")
            if raw:
                out.append(_decode_raw(str(raw)))
        return out
    finally:
        if own:
            await client.aclose()
