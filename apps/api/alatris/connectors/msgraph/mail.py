"""Microsoft Graph mail client (read-only) — thread resolve, raw fetch, delta sync.

Raw ``httpx`` so it's mockable with ``httpx.MockTransport``. The Graph equivalents
of the Gmail client:

* thread = ``conversationId`` (a message carries it);
* a message's raw RFC822 (MIME) comes from ``/messages/{id}/$value`` (NOT JSON);
* an RFC822 Message-ID resolves to its conversation via ``$filter=internetMessageId``;
* ongoing sync is ``/me/mailFolders/inbox/messages/delta`` with an opaque deltaLink
  cursor (delta expiry → 410, caller bounded-resyncs).

The fetched MIME feeds straight into the existing ingest-mailbox parser + pipeline.
"""

from __future__ import annotations

from typing import Any

import httpx

GRAPH_BASE = "https://graph.microsoft.com/v1.0/me"
MAIL_DELTA_URL = f"{GRAPH_BASE}/mailFolders/inbox/messages/delta"
_TIMEOUT = 30.0

# Header set the routing classifier needs (metadata only — never the body).
_METADATA_SELECT = (
    "internetMessageId,subject,from,toRecipients,ccRecipients,sentDateTime,conversationId"
)


class DeltaExpired(RuntimeError):
    """The stored deltaLink is too old (Graph 410) — caller should bounded-resync."""


def _auth(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def _get_json(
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


async def resolve_conversation_id(
    access_token: str, rfc822_message_id: str, *, client: httpx.AsyncClient | None = None
) -> str | None:
    """Resolve an RFC822 Message-ID to its Graph ``conversationId``.

    Graph filters mail by the full ``internetMessageId`` (angle brackets included),
    which is more precise than ``$search`` for an exact id lookup.
    """
    mid = rfc822_message_id.strip()
    if not mid.startswith("<"):
        mid = f"<{mid.strip('<>')}>"
    escaped = mid.replace("'", "''")
    data = await _get_json(
        f"{GRAPH_BASE}/messages",
        access_token,
        {
            "$filter": f"internetMessageId eq '{escaped}'",
            "$select": "id,conversationId",
            "$top": "1",
        },
        client,
    )
    messages = data.get("value") or []
    if not messages:
        return None
    return str(messages[0].get("conversationId") or "") or None


async def list_conversation_message_ids(
    access_token: str, conversation_id: str, *, client: httpx.AsyncClient | None = None
) -> list[str]:
    """Return every message id in a conversation, oldest first (paginated)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        escaped = conversation_id.replace("'", "''")
        url: str | None = f"{GRAPH_BASE}/messages"
        # Graph rejects $filter on conversationId combined with $orderby on a different
        # field ("InefficientFilter" 400), so fetch unordered and sort client-side.
        params: dict[str, str] | None = {
            "$filter": f"conversationId eq '{escaped}'",
            "$select": "id,receivedDateTime",
            "$top": "50",
        }
        rows: list[tuple[str, str]] = []
        while url is not None:
            resp = await client.get(url, headers=_auth(access_token), params=params)
            resp.raise_for_status()
            data = resp.json()
            rows.extend(
                (str(m["id"]), str(m.get("receivedDateTime") or ""))
                for m in (data.get("value") or [])
                if m.get("id")
            )
            url = data.get("@odata.nextLink")  # already a full URL with the params baked in
            params = None
        rows.sort(key=lambda r: r[1])  # oldest first (ISO-8601 sorts lexically)
        return [mid for mid, _ in rows]
    finally:
        if own:
            await client.aclose()


async def get_message_raw(
    access_token: str, message_id: str, *, client: httpx.AsyncClient | None = None
) -> bytes | None:
    """Fetch a single message's raw RFC822 (MIME) bytes; None if gone (404).

    ``/messages/{id}/$value`` returns the MIME directly (not JSON).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            f"{GRAPH_BASE}/messages/{message_id}/$value", headers=_auth(access_token)
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.content or None
    finally:
        if own:
            await client.aclose()


async def get_thread_raw_messages(
    access_token: str, conversation_id: str, *, client: httpx.AsyncClient | None = None
) -> list[bytes]:
    """Return every message in a conversation as raw RFC822 bytes (thread order)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        ids = await list_conversation_message_ids(access_token, conversation_id, client=client)
        out: list[bytes] = []
        for mid in ids:
            raw = await get_message_raw(access_token, mid, client=client)
            if raw:
                out.append(raw)
        return out
    finally:
        if own:
            await client.aclose()


async def get_message_metadata(
    access_token: str, message_id: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any] | None:
    """Fetch a message's header fields only (``$select``) — never the body. None on 404."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            f"{GRAPH_BASE}/messages/{message_id}",
            headers=_auth(access_token),
            params={"$select": _METADATA_SELECT},
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if own:
            await client.aclose()


def _addr(recipient: dict[str, Any]) -> str:
    return str((recipient.get("emailAddress") or {}).get("address") or "")


def metadata_to_headers_bytes(message: dict[str, Any]) -> bytes:
    """Build headers-only RFC822 bytes from a Graph metadata message (NO body).

    Feeding this to ``parse_mail`` yields a ParsedMail with sender/recipients/
    subject/message-id for the classifier and an empty body.
    """
    from_addr = _addr(message.get("from") or {})
    to = ", ".join(_addr(r) for r in (message.get("toRecipients") or []) if _addr(r))
    cc = ", ".join(_addr(r) for r in (message.get("ccRecipients") or []) if _addr(r))
    lines = [
        f"Message-ID: {message.get('internetMessageId', '')}",
        f"From: {from_addr}",
        f"To: {to}",
        f"Subject: {message.get('subject', '')}",
        f"Date: {message.get('sentDateTime', '')}",
    ]
    if cc:
        lines.insert(3, f"Cc: {cc}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")


# -- ongoing sync (messages/delta) -------------------------------------------


async def delta_baseline(access_token: str, *, client: httpx.AsyncClient | None = None) -> str:
    """Return a deltaLink representing 'now' (no historical backfill).

    ``$deltatoken=latest`` skips enumerating the existing mailbox and hands back a
    deltaLink to start change-tracking from this moment.
    """
    data = await _get_json(MAIL_DELTA_URL, access_token, {"$deltatoken": "latest"}, client)
    return str(data.get("@odata.deltaLink") or "")


async def list_delta(
    access_token: str, delta_link: str, *, client: httpx.AsyncClient | None = None
) -> tuple[list[tuple[str, str]], str]:
    """Return (added ``(message_id, conversation_id)`` pairs, the next deltaLink).

    Pages ``@odata.nextLink`` until ``@odata.deltaLink``. Raises :class:`DeltaExpired`
    on a 410 (the stored deltaLink is too old).
    """
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        refs: list[tuple[str, str]] = []
        url = delta_link
        next_delta = delta_link
        while url:
            resp = await client.get(url, headers=_auth(access_token))
            if resp.status_code == 410:
                raise DeltaExpired(delta_link)
            resp.raise_for_status()
            data = resp.json()
            for msg in data.get("value") or []:
                if "@removed" in msg:
                    continue  # deletion/move — nothing to ingest
                mid, cid = msg.get("id"), msg.get("conversationId")
                if mid and cid:
                    refs.append((str(mid), str(cid)))
            if data.get("@odata.nextLink"):
                url = str(data["@odata.nextLink"])
                continue
            next_delta = str(data.get("@odata.deltaLink") or next_delta)
            break
        return refs, next_delta
    finally:
        if own:
            await client.aclose()


async def list_recent_message_ids(
    access_token: str, limit: int, *, client: httpx.AsyncClient | None = None
) -> list[tuple[str, str]]:
    """Return the most-recent inbox ``(message_id, conversation_id)`` pairs (bounded resync).

    Scoped to the inbox to match the delta baseline (``mailFolders/inbox/messages/delta``);
    querying all folders would resync Sent/Drafts/etc. that ongoing sync never tracks.
    """
    data = await _get_json(
        f"{GRAPH_BASE}/mailFolders/inbox/messages",
        access_token,
        {
            "$top": str(limit),
            "$select": "id,conversationId",
            "$orderby": "receivedDateTime desc",
        },
        client,
    )
    return [
        (str(m["id"]), str(m.get("conversationId") or ""))
        for m in (data.get("value") or [])
        if m.get("id")
    ]
