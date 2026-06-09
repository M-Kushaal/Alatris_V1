"""Delete-deal lifecycle (Workstream J): removes all data and audits the deletion."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from alatris.core.vectors import get_vector_store
from alatris.models.audit_log import AuditLog


async def test_delete_deal_removes_everything_and_audits(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    created = await client.post(
        "/v1/deals", json={"codename": "Doomed Deal", "mandate_type": "sell_side"}
    )
    deal_id = created.json()["id"]
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[
            (
                "files",
                ("doc.txt", b"The purchase price is $100m; exclusivity is 60 days.", "text/plain"),
            )
        ],
    )
    # Sanity: the item produced chunk vectors.
    assert get_vector_store().count() >= 1

    resp = await client.delete(f"/v1/deals/{deal_id}")
    assert resp.status_code == 200
    report = resp.json()
    assert report["items"] >= 1
    assert report["chunks"] >= 1

    # The deal is gone and its vectors are removed.
    assert (await client.get(f"/v1/deals/{deal_id}")).status_code == 404
    assert get_vector_store().count() == 0

    # The deletion is audited.
    async with session_factory() as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "deal_deleted")))
            .scalars()
            .all()
        )
        assert any(r.target_id == deal_id for r in rows)


async def test_delete_unknown_deal_returns_404(client: AsyncClient) -> None:
    import uuid

    resp = await client.delete(f"/v1/deals/{uuid.uuid4()}")
    assert resp.status_code == 404
