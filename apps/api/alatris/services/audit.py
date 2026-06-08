"""Append-only audit log (Phase 4 §2.1).

Every scope mutation, connection change, suggestion decision, and export is
recorded here. Rows are only ever INSERTed — never updated or deleted in code.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.audit_log import AuditLog


async def write_audit(
    session: AsyncSession,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append one audit entry. Never raises on detail content; caller owns the txn."""
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail or {},
        )
    )
