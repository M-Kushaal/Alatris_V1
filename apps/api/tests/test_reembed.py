"""Re-embed idempotency (Workstream C).

Runs the real ``reembed`` against the in-memory SQLite fixture + the in-process
vector store (mock gateway), asserting the second run re-embeds nothing.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import async_sessionmaker

from alatris.models.chunk import Chunk
from alatris.models.item import Item
from scripts.reembed import reembed


async def test_reembed_is_idempotent(engine: object, session_factory: async_sessionmaker) -> None:
    async with session_factory() as session:
        item = Item(
            item_type="document",
            sub_type="term_sheet",
            data_layer="primary",
            source="upload",
            status="ready",
            item_metadata={},
        )
        session.add(item)
        await session.flush()
        session.add_all(
            [
                Chunk(item_id=item.id, chunk_index=0, chunk_text="the purchase price is $100m"),
                Chunk(item_id=item.id, chunk_index=1, chunk_text="exclusivity period is 60 days"),
            ]
        )
        await session.commit()

    first = await reembed(engine=engine)
    assert first == {"embedded": 2, "skipped": 0, "total": 2}

    # Second run: text unchanged -> every chunk is skipped, nothing re-embedded,
    # and the count check still passes.
    second = await reembed(engine=engine)
    assert second == {"embedded": 0, "skipped": 2, "total": 2}
