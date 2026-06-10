"""One-off Neo4j Aura verification (operational, not part of CI).

1. Connectivity (retries while a fresh instance spins up).
2. Relationship-sync path: write nodes + edges via the app's GraphSync, then a
   2-hop read to confirm WORKS_AT -> BUYER_IN traversal.
3. Reconcile path: insert entities in Postgres, run reconcile_graph, confirm the
   nodes were (re)built in Neo4j.

Only creates nodes prefixed ``verify-`` plus two throwaway Postgres entities, and
cleans both up. Run from apps/api with the real .env:
    uv run python scripts/verify_neo4j.py
"""

from __future__ import annotations

import asyncio
import time
import uuid

from neo4j import GraphDatabase
from sqlalchemy import delete

from alatris.core.config import get_settings
from alatris.core.db import get_sessionmaker
from alatris.intelligence.graph_sync import _connect, reconcile_graph
from alatris.models.entity import Entity


def _driver(settings):  # type: ignore[no-untyped-def]
    auth = (settings.neo4j_user, settings.neo4j_password) if settings.neo4j_password else None
    return GraphDatabase.driver(settings.neo4j_uri, auth=auth)


def _verify_connectivity(settings, timeout_s: int = 120) -> bool:
    deadline = time.time() + timeout_s
    last: Exception | None = None
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        try:
            driver = _driver(settings)
            driver.verify_connectivity()
            driver.close()
            print(f"CONNECTIVITY_OK (attempt {attempt})")
            return True
        except Exception as exc:  # noqa: BLE001
            last = exc
            print(f"  attempt {attempt} not ready ({type(exc).__name__}); waiting 10s...")
            time.sleep(10)
    print(f"CONNECTIVITY_FAILED: {type(last).__name__}: {str(last)[:160]}")
    return False


async def main() -> int:
    settings = get_settings()
    print(f"URI: {settings.neo4j_uri}  enabled: {settings.neo4j_enabled}")
    if not settings.neo4j_enabled:
        print("NEO4J_ENABLED is false — nothing to verify.")
        return 1
    if not _verify_connectivity(settings):
        return 1

    # --- 2. Relationship-sync path via the app's GraphSync -------------------
    person, company, deal = (f"verify-{uuid.uuid4()}" for _ in range(3))
    graph = _connect()
    if graph is None:
        print("ERROR: _connect() returned None (driver/auth problem)")
        return 1
    graph.sync_entity(pg_id=person, name="Alice Banker", entity_type="person")
    graph.sync_entity(pg_id=company, name="Apex Capital", entity_type="company")
    graph.sync_entity(pg_id=deal, name="Project Atlas", entity_type="deal")
    graph.sync_co_occurrence(a=person, b=company, last_seen="2026-06-09")
    graph.sync_works_at(person=person, company=company)
    graph.sync_buyer_in(company=company, deal=deal, status="bidding")
    try:  # flush the auto-commit session so a fresh reader sees the writes
        graph._runner.close()
    except Exception:  # noqa: BLE001
        pass

    driver = _driver(settings)
    two_hop, _, _ = driver.execute_query(
        "MATCH p=(:Entity {pg_id:$p})-[:WORKS_AT]->(:Entity)-[:BUYER_IN]->(:Entity {pg_id:$d}) "
        "RETURN count(p) AS n",
        p=person,
        d=deal,
        database_=settings.neo4j_database,
    )
    hop_count = two_hop[0]["n"]
    reach, _, _ = driver.execute_query(
        "MATCH (:Entity {pg_id:$p})-[*1..2]-(n:Entity) RETURN DISTINCT n.pg_id AS pid",
        p=person,
        database_=settings.neo4j_database,
    )
    reachable = {r["pid"] for r in reach}
    includes_both = company in reachable and deal in reachable
    print(f"2-HOP WORKS_AT->BUYER_IN path count: {hop_count}")
    print(f"2-hop reachable from person includes company+deal: {includes_both}")
    driver.execute_query(
        "MATCH (e:Entity) WHERE e.pg_id STARTS WITH 'verify-' DETACH DELETE e",
        database_=settings.neo4j_database,
    )
    driver.close()
    write_read_ok = hop_count == 1 and company in reachable and deal in reachable
    print(f"GRAPH_WRITE_2HOP_READ: {'OK' if write_read_ok else 'FAILED'}")

    # --- 3. Reconcile path: Postgres entities -> Neo4j nodes -----------------
    sessionmaker = get_sessionmaker()
    ids: list[str] = []
    async with sessionmaker() as session:
        for name, etype in (("Reconcile Buyer Co", "company"), ("Reconcile Person", "person")):
            entity = Entity(entity_type=etype, name=name, status="confirmed", entity_metadata={})
            session.add(entity)
            await session.flush()
            ids.append(str(entity.id))
        await session.commit()

    async with sessionmaker() as session:
        report = await reconcile_graph(session)
    print(f"RECONCILE REPORT: {report}")

    driver = _driver(settings)
    found, _, _ = driver.execute_query(
        "MATCH (e:Entity) WHERE e.pg_id IN $ids RETURN e.pg_id AS pid, e.name AS name",
        ids=ids,
        database_=settings.neo4j_database,
    )
    print(f"reconciled nodes found in Neo4j: {len(found)} of {len(ids)}")
    reconcile_ok = len(found) == len(ids)

    # cleanup: remove the throwaway entities from both stores
    async with sessionmaker() as session:
        await session.execute(delete(Entity).where(Entity.id.in_([uuid.UUID(i) for i in ids])))
        await session.commit()
    driver.execute_query(
        "MATCH (e:Entity) WHERE e.pg_id IN $ids DETACH DELETE e",
        ids=ids,
        database_=settings.neo4j_database,
    )
    driver.close()
    print(f"RECONCILE_REBUILD: {'OK' if reconcile_ok else 'FAILED'}")

    overall = write_read_ok and reconcile_ok
    print(f"\nNEO4J VERIFICATION: {'ALL OK' if overall else 'PROBLEMS'}")
    return 0 if overall else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
