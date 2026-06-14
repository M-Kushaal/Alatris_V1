"""OneDrive REST client (read-only) — delta poll + file fetch (§2.4).

Raw ``httpx`` so it's mockable. Used for watched deal folders (drive delta) and
Teams meeting transcripts (the OneDrive "Recordings" folder). Polls the user's own
drive (``/me/drive``) only; the changed DriveItems of that one delta feed are routed
by ``parentReference.id``. (Per-driveId SharePoint document libraries would each need
their own ``/drives/{id}/root/delta`` loop — not yet implemented.)
"""

from __future__ import annotations

from typing import Any

import httpx

DRIVE_BASE = "https://graph.microsoft.com/v1.0/me/drive"
ROOT_DELTA_URL = f"{DRIVE_BASE}/root/delta"
_TIMEOUT = 60.0


class ChangesExpired(RuntimeError):
    """The OneDrive delta token is too old (HTTP 410) — re-baseline + bounded resync."""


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


async def get_start_delta_link(
    access_token: str, *, client: httpx.AsyncClient | None = None
) -> str:
    """A deltaLink representing 'now' (only later changes are returned)."""
    data = await _get_json(ROOT_DELTA_URL, access_token, {"token": "latest"}, client)
    return str(data.get("@odata.deltaLink") or "")


async def list_changes(
    access_token: str, delta_link: str, *, client: httpx.AsyncClient | None = None
) -> tuple[list[dict[str, Any]], str]:
    """Return (changed DriveItems, the next deltaLink) since ``delta_link`` (paged)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        items: list[dict[str, Any]] = []
        url = delta_link
        next_delta = delta_link
        while url:
            resp = await client.get(url, headers=_auth(access_token))
            if resp.status_code == 410:
                # deltaLink too old — caller must re-baseline + bounded-resync, else the
                # same dead token re-issues forever and the feed wedges.
                raise ChangesExpired(delta_link)
            resp.raise_for_status()
            data = resp.json()
            items.extend(data.get("value") or [])
            if data.get("@odata.nextLink"):
                url = str(data["@odata.nextLink"])
                continue
            next_delta = str(data.get("@odata.deltaLink") or next_delta)
            break
        return items, next_delta
    finally:
        if own:
            await client.aclose()


async def list_folder_children(
    access_token: str, folder_id: str, *, limit: int, client: httpx.AsyncClient | None = None
) -> list[dict[str, Any]]:
    """List DriveItems directly in a folder, most-recent first (bounded resync after expiry)."""
    data = await _get_json(
        f"{DRIVE_BASE}/items/{folder_id}/children",
        access_token,
        {"$top": str(limit), "$orderby": "lastModifiedDateTime desc"},
        client,
    )
    return list(data.get("value") or [])[:limit]


async def download_file(
    access_token: str, item_id: str, *, client: httpx.AsyncClient | None = None
) -> bytes | None:
    """Download a DriveItem's bytes via ``/items/{id}/content``; None on 404."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            f"{DRIVE_BASE}/items/{item_id}/content", headers=_auth(access_token)
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.content or None
    finally:
        if own:
            await client.aclose()


async def find_folder_id_by_name(
    access_token: str, name: str, *, client: httpx.AsyncClient | None = None
) -> str | None:
    """Resolve a top-level folder id by name via path addressing (e.g. 'Recordings')."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            f"{DRIVE_BASE}/root:/{name}",
            headers=_auth(access_token),
            params={"$select": "id,folder,name"},
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        return str(data["id"]) if data.get("id") and data.get("folder") is not None else None
    finally:
        if own:
            await client.aclose()


def item_mime_type(file_meta: dict[str, Any]) -> str:
    """The DriveItem's content MIME type (from the ``file`` facet)."""
    return str((file_meta.get("file") or {}).get("mimeType") or "")


def parent_folder_id(file_meta: dict[str, Any]) -> str:
    """The id of the DriveItem's parent folder."""
    return str((file_meta.get("parentReference") or {}).get("id") or "")
