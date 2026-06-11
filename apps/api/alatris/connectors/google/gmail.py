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


async def _get_optional(
    url: str, access_token: str, params: dict[str, str], client: httpx.AsyncClient | None
) -> dict[str, Any] | None:
    """GET that returns None on 404.

    ``history.list`` can reference a message that has since been deleted/moved (e.g.
    a draft id superseded by the sent message) — fetching it 404s, which must not
    crash the whole poll.
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(url, headers=_auth(access_token), params=params)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if own:
            await client.aclose()


async def get_message_raw(
    access_token: str, message_id: str, *, client: httpx.AsyncClient | None = None
) -> bytes | None:
    """Fetch a single message's raw RFC822 bytes; None if the message is gone (404)."""
    data = await _get_optional(
        f"{GMAIL_BASE}/messages/{message_id}", access_token, {"format": "raw"}, client
    )
    if data is None:
        return None
    raw = data.get("raw")
    return _decode_raw(str(raw)) if raw else None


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
        out: list[bytes] = []
        for message in thread.get("messages") or []:
            mid = message.get("id")
            if not mid:
                continue
            raw = await get_message_raw(access_token, str(mid), client=client)
            if raw:
                out.append(raw)
        return out
    finally:
        if own:
            await client.aclose()


# -- ongoing sync (history.list) ---------------------------------------------

_METADATA_HEADERS = (
    "From",
    "To",
    "Cc",
    "Subject",
    "Date",
    "Message-ID",
    "References",
    "In-Reply-To",
)


class HistoryExpired(RuntimeError):
    """``startHistoryId`` is too old (Gmail 404) — caller should full-resync."""


async def get_profile_history_id(
    access_token: str, *, client: httpx.AsyncClient | None = None
) -> str:
    """Return the mailbox's current ``historyId`` (the sync baseline)."""
    data = await _get(f"{GMAIL_BASE}/profile", access_token, {}, client)
    return str(data.get("historyId") or "")


async def get_message_metadata(
    access_token: str, message_id: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any] | None:
    """Fetch a message's headers only (``format=metadata``) — never the body.

    Used by the routing classifier so a message that isn't scoped in has its body
    neither fetched nor persisted. Returns None if the message is gone (404).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        params: dict[str, str | list[str]] = {
            "format": "metadata",
            "metadataHeaders": list(_METADATA_HEADERS),
        }
        resp = await client.get(
            f"{GMAIL_BASE}/messages/{message_id}", headers=_auth(access_token), params=params
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if own:
            await client.aclose()


def metadata_to_headers_bytes(message: dict[str, Any]) -> bytes:
    """Build headers-only RFC822 bytes from a metadata-format message (NO body).

    Feeding this to ``parse_mail`` yields a ParsedMail with the sender/recipients/
    subject/message-id the classifier needs and an empty body.
    """
    headers = (message.get("payload") or {}).get("headers") or []
    lines = [f"{h.get('name', '')}: {h.get('value', '')}" for h in headers if h.get("name")]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")


async def list_history(
    access_token: str, start_history_id: str, *, client: httpx.AsyncClient | None = None
) -> tuple[list[tuple[str, str]], str]:
    """Return (added ``(message_id, thread_id)`` pairs, latest ``historyId``).

    Raises :class:`HistoryExpired` on a 404 (the ``startHistoryId`` is too old).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        refs: list[tuple[str, str]] = []
        latest = str(start_history_id)
        page_token: str | None = None
        while True:
            params = {
                "startHistoryId": str(start_history_id),
                "historyTypes": "messageAdded",
            }
            if page_token:
                params["pageToken"] = page_token
            resp = await client.get(
                f"{GMAIL_BASE}/history", headers=_auth(access_token), params=params
            )
            if resp.status_code == 404:
                raise HistoryExpired(str(start_history_id))
            resp.raise_for_status()
            data = resp.json()
            latest = str(data.get("historyId") or latest)
            for record in data.get("history") or []:
                for added in record.get("messagesAdded") or []:
                    msg = added.get("message") or {}
                    mid, tid = msg.get("id"), msg.get("threadId")
                    if mid and tid:
                        refs.append((str(mid), str(tid)))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return refs, latest
    finally:
        if own:
            await client.aclose()


async def list_recent_message_ids(
    access_token: str, limit: int, *, client: httpx.AsyncClient | None = None
) -> list[tuple[str, str]]:
    """Return the most-recent ``(message_id, thread_id)`` pairs (bounded resync)."""
    data = await _get(f"{GMAIL_BASE}/messages", access_token, {"maxResults": str(limit)}, client)
    return [
        (str(m["id"]), str(m.get("threadId") or ""))
        for m in (data.get("messages") or [])
        if m.get("id")
    ]
