"""SyncState writer (Workstream F).

Records when a connection's mailbox last produced data, so the sync indicator
(``GET /v1/sync/status``) reflects real last-sync state instead of a hardcoded
value. Upserts on the ``(provider, mailbox, resource)`` tuple.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.sync_state import SyncState


async def update_sync_state(
    session: AsyncSession,
    provider: str,
    mailbox: str | None,
    resource: str = "mail",
    *,
    cursor: str | None = None,
    last_synced_at: datetime | None = None,
) -> SyncState:
    """Create or update the SyncState row for ``(provider, mailbox, resource)``."""
    stamp = last_synced_at or datetime.now(UTC)
    existing = (
        await session.execute(
            select(SyncState).where(
                SyncState.provider == provider,
                SyncState.mailbox == mailbox,
                SyncState.resource == resource,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.last_synced_at = stamp
        if cursor is not None:
            existing.cursor = cursor
        await session.flush()
        return existing
    state = SyncState(
        provider=provider,
        mailbox=mailbox,
        resource=resource,
        cursor=cursor,
        last_synced_at=stamp,
    )
    session.add(state)
    await session.flush()
    return state
