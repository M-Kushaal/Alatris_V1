"""Celery task: process one ingested item through the pipeline.

The worker is a separate process with no running event loop, so the async
pipeline runner is driven via ``asyncio.run`` over a fresh session. The task is
idempotent on item status (see :func:`alatris.pipeline.runner.run_item_pipeline`).
"""

from __future__ import annotations

import asyncio

from alatris.core.db import get_sessionmaker
from alatris.workers.celery_app import celery_app


async def _process(item_id: str, force: bool) -> str:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        from alatris.pipeline.runner import run_item_pipeline

        try:
            item = await run_item_pipeline(session, item_id, force=force)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    return item.status if item is not None else "missing"


@celery_app.task(name="alatris.process_item")  # type: ignore[untyped-decorator]
def process_item(item_id: str, force: bool = False) -> str:
    """Run the ingestion pipeline for ``item_id``; returns the final item status."""
    return asyncio.run(_process(item_id, force))
