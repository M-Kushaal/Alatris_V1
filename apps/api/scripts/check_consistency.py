"""Vector/chunk consistency check (Phase 1 Exit Gate, hard no-go on divergence).

Asserts the vector store's point count equals the ``chunks`` row count. A
mismatch means an item embedded into Qdrant without a row (or vice versa) and
blocks the gate. Run against the real stack (Postgres + Qdrant):

    DATABASE_URL=... VECTOR_BACKEND=qdrant QDRANT_URL=... \
      uv run python scripts/check_consistency.py

Exits non-zero on divergence.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine

from alatris.core.config import get_settings
from alatris.core.vectors import get_vector_store
from alatris.models.chunk import Chunk


async def _chunk_count(database_url: str) -> int:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(select(func.count()).select_from(Chunk))
            return int(result.scalar_one())
    finally:
        await engine.dispose()


def main() -> int:
    settings = get_settings()
    if settings.vector_backend == "memory":
        print(
            "WARNING: VECTOR_BACKEND=memory is process-local; this check is only "
            "meaningful against a shared store (qdrant). Reporting anyway."
        )

    rows = asyncio.run(_chunk_count(settings.database_url))
    points = get_vector_store().count()

    print(f"chunks rows : {rows}")
    print(f"vector points: {points}")
    if rows == points:
        print("OK: vector point count matches chunk row count.")
        return 0
    print(f"DIVERGENCE: {abs(rows - points)} difference (hard no-go).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
