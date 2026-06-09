"""Delete a deal and every trace of it (Workstream J).

Removes items, chunks, vectors (chunk + refs), raw files, and all deal-scoped
rows (subscriptions, participants, suggestions, coverage gaps, query logs, ingest
addresses, dashboard views), then the deal entity and best-effort Neo4j nodes.
Writes an audit row and returns a completion report of counts. The append-only
audit log itself is preserved. Caller owns the transaction.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.core.problems import ProblemException
from alatris.core.storage import get_object_store
from alatris.core.vectors import get_ref_vector_store, get_vector_store
from alatris.models.chunk import Chunk
from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.ingest_address import IngestAddress
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.participant import DealParticipant
from alatris.models.query_log import QueryLog
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.views import ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline
from alatris.services.audit import write_audit

DEAL_LINK_TYPE = "belongs_to_deal"
_log = logging.getLogger("alatris")

# Deal-scoped tables keyed by a ``deal_id`` column, wiped wholesale.
_DEAL_SCOPED = (
    ConversationSubscription,
    DealParticipant,
    ScopeSuggestion,
    CoverageGap,
    QueryLog,
    IngestAddress,
    ViewBuyerPipeline,
    ViewTermsheetMatrix,
    ViewTimeline,
)


def _delete_graph_node(deal_id: uuid.UUID) -> bool:
    """Best-effort Neo4j node removal; no-op when Neo4j is disabled/unreachable."""
    if not get_settings().neo4j_enabled:
        return False
    try:  # pragma: no cover - requires a live Neo4j
        from alatris.intelligence.graph_sync import _connect

        graph = _connect()
        if graph is None:
            return False
        graph._runner.run("MATCH (n {pg_id: $id}) DETACH DELETE n", {"id": str(deal_id)})
        return True
    except Exception:  # noqa: BLE001 - graph is best-effort
        return False


async def delete_deal(
    session: AsyncSession, deal_id: str | uuid.UUID, *, actor: str = "system"
) -> dict[str, Any]:
    """Delete a deal and all its data; return a counts report. 404 if not a deal."""
    try:
        deal_uuid = deal_id if isinstance(deal_id, uuid.UUID) else uuid.UUID(str(deal_id))
    except ValueError:
        raise ProblemException(
            status=404, title="Deal not found", detail=f"No deal exists with id {deal_id!r}."
        ) from None
    deal = await session.get(Entity, deal_uuid)
    if deal is None or deal.entity_type != "deal":
        raise ProblemException(
            status=404, title="Deal not found", detail=f"No deal exists with id {deal_id!r}."
        )

    # Items linked to the deal (+ their raw-file keys).
    item_rows = (
        await session.execute(
            select(Item.id, Item.file_path)
            .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
            .where(
                ItemEntityLink.entity_id == deal_uuid,
                ItemEntityLink.link_type == DEAL_LINK_TYPE,
            )
        )
    ).all()
    item_ids = [row[0] for row in item_rows]
    file_paths = [row[1] for row in item_rows if row[1]]

    # Vectors (chunk + refs) and raw files live outside Postgres.
    store = get_vector_store()
    ref_store = get_ref_vector_store()
    storage = get_object_store()
    vectors_deleted = 0
    for item_pk in item_ids:
        vectors_deleted += store.delete_by_item(str(item_pk))
        ref_store.delete_by_item(str(item_pk))
    files_deleted = 0
    for path in file_paths:
        try:
            storage.delete(path)
            files_deleted += 1
        except Exception:  # noqa: BLE001 - a missing file must not block deletion
            _log.warning("raw file delete skipped: %s", path)

    chunk_count = 0
    if item_ids:
        chunk_count = int(
            (
                await session.execute(
                    select(func.count()).select_from(Chunk).where(Chunk.item_id.in_(item_ids))
                )
            ).scalar_one()
        )
        # Explicit deletes (don't rely on DB cascade — off by default on SQLite).
        await session.execute(delete(Chunk).where(Chunk.item_id.in_(item_ids)))
        await session.execute(delete(ItemEntityLink).where(ItemEntityLink.item_id.in_(item_ids)))
        await session.execute(delete(Item).where(Item.id.in_(item_ids)))

    scoped_counts: dict[str, int] = {}
    for model in _DEAL_SCOPED:
        result = await session.execute(delete(model).where(model.deal_id == deal_uuid))
        scoped_counts[model.__tablename__] = int(getattr(result, "rowcount", 0) or 0)

    # Any remaining links pointing at the deal entity, then the entity itself.
    await session.execute(delete(ItemEntityLink).where(ItemEntityLink.entity_id == deal_uuid))
    await session.delete(deal)
    await session.flush()

    graph_deleted = _delete_graph_node(deal_uuid)

    report: dict[str, Any] = {
        "deal_id": str(deal_uuid),
        "items": len(item_ids),
        "chunks": chunk_count,
        "vectors": vectors_deleted,
        "raw_files": files_deleted,
        "graph_node_deleted": graph_deleted,
        **scoped_counts,
    }
    await write_audit(
        session,
        actor=actor,
        action="deal_deleted",
        target_type="deal",
        target_id=str(deal_uuid),
        detail=report,
    )
    await session.flush()
    return report
