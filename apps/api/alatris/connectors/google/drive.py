"""Drive REST client (read-only) — changes poll + file fetch (Phase 4 §2.5).

Raw ``httpx`` so it's mockable. Used for watched deal folders (changes API) and
Meet transcripts (the "Meet Recordings" folder). Google-native docs are exported to
text/plain; binary files are downloaded with ``alt=media``.
"""

from __future__ import annotations

from typing import Any

import httpx

DRIVE_BASE = "https://www.googleapis.com/drive/v3"
FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
_FILE_FIELDS = "id,name,mimeType,modifiedTime,trashed,parents"
_TIMEOUT = 60.0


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


class ChangesExpired(RuntimeError):
    """The Drive changes pageToken is too old (HTTP 410) — re-baseline + resync."""


async def get_start_page_token(
    access_token: str, *, client: httpx.AsyncClient | None = None
) -> str:
    """The changes cursor baseline (only changes after this are returned)."""
    data = await _get(f"{DRIVE_BASE}/changes/startPageToken", access_token, {}, client)
    return str(data.get("startPageToken") or "")


async def list_changes(
    access_token: str, page_token: str, *, client: httpx.AsyncClient | None = None
) -> tuple[list[dict[str, Any]], str]:
    """Return (change records, the next cursor) since ``page_token`` (paginated)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        changes: list[dict[str, Any]] = []
        cursor = page_token
        while True:
            params = {
                "pageToken": cursor,
                "spaces": "drive",
                "includeRemoved": "false",
                "pageSize": "100",
                "fields": (
                    f"changes(fileId,removed,file({_FILE_FIELDS})),newStartPageToken,nextPageToken"
                ),
            }
            resp = await client.get(
                f"{DRIVE_BASE}/changes", headers=_auth(access_token), params=params
            )
            if resp.status_code == 410:
                # Page token too old — the caller must re-baseline and bounded-resync,
                # else the same stale token re-issues forever and the feed wedges.
                raise ChangesExpired(str(page_token))
            resp.raise_for_status()
            data = resp.json()
            changes.extend(data.get("changes") or [])
            next_token = data.get("nextPageToken")
            if next_token:
                cursor = str(next_token)
                continue
            return changes, str(data.get("newStartPageToken") or cursor)
    finally:
        if own:
            await client.aclose()


async def list_folder_files(
    access_token: str, folder_id: str, *, limit: int, client: httpx.AsyncClient | None = None
) -> list[dict[str, Any]]:
    """List non-trashed files directly in a folder (bounded resync after expiry)."""
    data = await _get(
        f"{DRIVE_BASE}/files",
        access_token,
        {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": f"files({_FILE_FIELDS})",
            "pageSize": str(limit),
            "orderBy": "modifiedTime desc",
        },
        client,
    )
    return list(data.get("files") or [])[:limit]


async def get_file_metadata(
    access_token: str, file_id: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any] | None:
    """File metadata (id/name/mimeType/modifiedTime/trashed/parents); None on 404."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        resp = await client.get(
            f"{DRIVE_BASE}/files/{file_id}",
            headers=_auth(access_token),
            params={"fields": _FILE_FIELDS},
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if own:
            await client.aclose()


async def download_file(
    access_token: str,
    file_id: str,
    mime_type: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> bytes | None:
    """Download a file's bytes. Google Docs export to text/plain; other Google-native
    types are unsupported (None). Binary files use ``alt=media``."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
    try:
        if mime_type.startswith("application/vnd.google-apps"):
            if mime_type != GOOGLE_DOC_MIME:
                return None  # sheets/slides/etc. not handled in v1
            url = f"{DRIVE_BASE}/files/{file_id}/export"
            params = {"mimeType": "text/plain"}
        else:
            url = f"{DRIVE_BASE}/files/{file_id}"
            params = {"alt": "media"}
        resp = await client.get(url, headers=_auth(access_token), params=params)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.content
    finally:
        if own:
            await client.aclose()


async def find_folder_id_by_name(
    access_token: str, name: str, *, client: httpx.AsyncClient | None = None
) -> str | None:
    """Resolve a folder id by exact name (used for the 'Meet Recordings' folder)."""
    escaped = name.replace("'", "\\'")
    data = await _get(
        f"{DRIVE_BASE}/files",
        access_token,
        {
            "q": f"name = '{escaped}' and mimeType = '{FOLDER_MIME}' and trashed = false",
            "fields": "files(id,name)",
            "pageSize": "1",
        },
        client,
    )
    files = data.get("files") or []
    return str(files[0]["id"]) if files else None
