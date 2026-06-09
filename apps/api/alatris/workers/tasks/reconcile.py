"""Nightly Neo4j reconcile (Workstream F).

Compares the graph node count against PostgreSQL and rebuilds on drift. A no-op
(degraded report) when Neo4j is disabled or unreachable.
"""

from __future__ import annotations

import asyncio

from alatris.intelligence.graph_sync import reconcile_graph
from alatris.workers.celery_app import celery_app


async def _reconcile() -> dict[str, int]:
    from alatris.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        try:
            report = await reconcile_graph(session)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    return report


@celery_app.task(name="alatris.reconcile_neo4j")  # type: ignore[untyped-decorator]
def reconcile_neo4j() -> dict[str, int]:
    """Reconcile Neo4j against Postgres (no-op when Neo4j is disabled)."""
    return asyncio.run(_reconcile())
