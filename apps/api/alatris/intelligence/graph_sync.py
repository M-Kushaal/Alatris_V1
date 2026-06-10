"""Neo4j graph sync (Phase 3 §2.6), behind ``NEO4J_ENABLED``.

Write-behind: entity nodes and aggregated entity-to-entity edges (WORKS_AT,
BUYER_IN, PARTICIPANT_IN, CO_OCCURS) mirror PostgreSQL, which stays the source of
truth. When Neo4j is disabled or unreachable, every call is a silent no-op so no
user-facing path can break (hard requirement).

The Cypher is real; the runtime is exercised only with the compose
``intelligence`` profile (Neo4j present). ``GraphSync`` takes an injected
``runner`` so the edge logic is unit-testable without a live database.
"""

from __future__ import annotations

import uuid
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.config import get_settings
from alatris.models.entity import Entity
from alatris.models.links import ItemEntityLink

# MERGE an entity node by its PostgreSQL id.
ENTITY_CYPHER = "MERGE (e:Entity {pg_id: $pg_id}) SET e.name = $name, e.type = $type"

# MERGE a co-occurrence edge, incrementing its weight each time the pair is seen.
CO_OCCURS_CYPHER = (
    "MERGE (a:Entity {pg_id: $a}) "
    "MERGE (b:Entity {pg_id: $b}) "
    "MERGE (a)-[r:CO_OCCURS]->(b) "
    "SET r.weight = coalesce(r.weight, 0) + 1, r.last_seen = $last_seen"
)

# MERGE a person→company employment edge.
WORKS_AT_CYPHER = (
    "MERGE (p:Entity {pg_id: $person}) "
    "MERGE (c:Entity {pg_id: $company}) "
    "MERGE (p)-[:WORKS_AT]->(c)"
)

# MERGE a company→deal buyer edge with its status.
BUYER_IN_CYPHER = (
    "MERGE (c:Entity {pg_id: $company}) "
    "MERGE (d:Entity {pg_id: $deal}) "
    "MERGE (c)-[r:BUYER_IN]->(d) "
    "SET r.status = $status"
)

COUNT_NODES_CYPHER = "MATCH (e:Entity) RETURN count(e) AS n"

# Deal-scoped subgraph: the deal node plus entities within two hops (buyer
# companies at one hop, their people at two), trimmed by CO_OCCURS weight.
DEAL_NODES_CYPHER = (
    "MATCH (d:Entity {pg_id: $deal_id}) "
    "MATCH (d)-[*1..2]-(n:Entity) "
    "RETURN DISTINCT n.pg_id AS pg_id, n.name AS name, n.type AS type "
    "LIMIT $max_nodes"
)
DEAL_EDGES_CYPHER = (
    "MATCH (d:Entity {pg_id: $deal_id}) "
    "MATCH (d)-[*0..2]-(a:Entity)-[r]-(b:Entity) "
    "WHERE a.pg_id < b.pg_id "
    "RETURN DISTINCT a.pg_id AS source, b.pg_id AS target, type(r) AS kind, "
    "coalesce(r.weight, 1) AS weight "
    "ORDER BY weight DESC LIMIT $max_edges"
)


class CypherRunner(Protocol):
    """Anything that can run a Cypher statement (a Neo4j session or a fake)."""

    def run(self, query: str, parameters: dict[str, Any]) -> Any: ...


class GraphSync:
    """Issues MERGE statements through an injected runner."""

    def __init__(self, runner: CypherRunner) -> None:
        self._runner = runner

    def sync_entity(self, *, pg_id: str, name: str, entity_type: str) -> None:
        self._runner.run(ENTITY_CYPHER, {"pg_id": pg_id, "name": name, "type": entity_type})

    def sync_co_occurrence(self, *, a: str, b: str, last_seen: str | None = None) -> None:
        self._runner.run(CO_OCCURS_CYPHER, {"a": a, "b": b, "last_seen": last_seen})

    def sync_works_at(self, *, person: str, company: str) -> None:
        self._runner.run(WORKS_AT_CYPHER, {"person": person, "company": company})

    def sync_buyer_in(self, *, company: str, deal: str, status: str) -> None:
        self._runner.run(BUYER_IN_CYPHER, {"company": company, "deal": deal, "status": status})


def _connect() -> GraphSync | None:
    """Return a GraphSync if Neo4j is enabled and reachable, else None."""
    settings = get_settings()
    if not settings.neo4j_enabled:
        return None
    try:  # pragma: no cover - requires a live Neo4j (compose 'intelligence' profile)
        from neo4j import GraphDatabase

        auth = (settings.neo4j_user, settings.neo4j_password) if settings.neo4j_password else None
        driver = GraphDatabase.driver(settings.neo4j_uri, auth=auth)
        session = driver.session(database=settings.neo4j_database)
        return GraphSync(session)
    except Exception:
        return None


DEAL_LINK_TYPE = "belongs_to_deal"


def _entity_domains(entity: Entity) -> set[str]:
    """Email domains associated with an entity, from its metadata."""
    meta = entity.entity_metadata or {}
    domains: set[str] = set()
    email = meta.get("email")
    if isinstance(email, str) and "@" in email:
        domains.add(email.rsplit("@", 1)[-1].strip().lower())
    domain = meta.get("domain")
    if isinstance(domain, str) and domain.strip():
        domains.add(domain.strip().lower())
    return domains


def employment_evidence(person: Entity, company: Entity) -> bool:
    """True only with evidence a person works at a company.

    Evidence is a shared email domain (the person's address/domain matches the
    company's), NOT mere co-mention in the same item. This prevents a WORKS_AT
    edge between every co-mentioned person↔company pair.
    """
    return bool(_entity_domains(person) & _entity_domains(company))


async def sync_item(session: AsyncSession, item_id: uuid.UUID) -> None:
    """Write-behind: mirror an item's entities + edges into Neo4j (best-effort).

    No-op when Neo4j is disabled/unreachable (PostgreSQL stays the source of
    truth). In production this would be enqueued; here it runs inline and is
    fully guarded so it can never break the ingestion path.
    """
    if not get_settings().neo4j_enabled:
        return
    graph = _connect()
    if graph is None:
        return
    try:  # pragma: no cover - requires a live Neo4j
        rows = (
            (
                await session.execute(
                    select(Entity)
                    .join(ItemEntityLink, ItemEntityLink.entity_id == Entity.id)
                    .where(ItemEntityLink.item_id == item_id)
                )
            )
            .scalars()
            .all()
        )
        people = [e for e in rows if e.entity_type == "person"]
        companies = [e for e in rows if e.entity_type == "company"]
        for entity in rows:
            graph.sync_entity(
                pg_id=str(entity.id), name=entity.name, entity_type=entity.entity_type
            )
        # CO_OCCURS for every co-mentioned pair; WORKS_AT for person↔company.
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                graph.sync_co_occurrence(a=str(a.id), b=str(b.id))
        for person in people:
            for company in companies:
                # Only emit WORKS_AT with evidence (shared email domain), not for
                # every co-mentioned person↔company pair.
                if employment_evidence(person, company):
                    graph.sync_works_at(person=str(person.id), company=str(company.id))
    except Exception:
        return  # Neo4j down degrades silently.


async def reconcile_graph(session: AsyncSession) -> dict[str, int]:
    """Compare node count vs PostgreSQL; rebuild on drift. Returns a drift report."""
    report = {"pg_entities": 0, "graph_nodes": 0, "rebuilt": 0}
    pg_count = int((await session.execute(select(func.count()).select_from(Entity))).scalar_one())
    report["pg_entities"] = pg_count
    graph = _connect()
    if graph is None:
        return report
    try:  # pragma: no cover - requires a live Neo4j
        result = graph._runner.run(COUNT_NODES_CYPHER, {})
        report["graph_nodes"] = int(next(iter(result))["n"])
        if report["graph_nodes"] != pg_count:
            report["rebuilt"] = await rebuild_graph(session)
    except Exception:
        return report
    return report


async def rebuild_graph(session: AsyncSession) -> int:
    """Re-sync every entity node from PostgreSQL. Returns nodes synced."""
    graph = _connect()
    if graph is None:
        return 0
    entities = (await session.execute(select(Entity))).scalars().all()
    synced = 0
    for entity in entities:  # pragma: no cover - requires a live Neo4j
        try:
            graph.sync_entity(
                pg_id=str(entity.id), name=entity.name, entity_type=entity.entity_type
            )
            synced += 1
        except Exception:
            continue
    return synced


def fetch_deal_graph(deal_id: str, *, max_nodes: int = 150, max_edges: int = 400) -> dict[str, Any]:
    """Return a deal-scoped subgraph in Cytoscape shape from Neo4j.

    Returns a degraded payload (``available=False``, empty lists) when Neo4j is
    disabled or unreachable, so the relationship view can show a clear degraded
    state while nothing else breaks (Phase 5 §2.4).
    """
    degraded: dict[str, Any] = {
        "available": False,
        "nodes": [],
        "edges": [],
        "node_count": 0,
        "edge_count": 0,
        "truncated": False,
    }
    graph = _connect()
    if graph is None:
        return degraded
    try:  # pragma: no cover - requires a live Neo4j ('intelligence' profile)
        node_rows = list(
            graph._runner.run(DEAL_NODES_CYPHER, {"deal_id": deal_id, "max_nodes": max_nodes})
        )
        edge_rows = list(
            graph._runner.run(DEAL_EDGES_CYPHER, {"deal_id": deal_id, "max_edges": max_edges})
        )
        node_ids = {row["pg_id"] for row in node_rows}
        nodes = [
            {"data": {"id": row["pg_id"], "label": row["name"], "type": row["type"]}}
            for row in node_rows
        ]
        edges = [
            {
                "data": {
                    "id": f"{row['source']}-{row['target']}-{row['kind']}",
                    "source": row["source"],
                    "target": row["target"],
                    "kind": row["kind"],
                    "weight": row["weight"],
                }
            }
            for row in edge_rows
            if row["source"] in node_ids and row["target"] in node_ids
        ]
        return {
            "available": True,
            "nodes": nodes,
            "edges": edges,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "truncated": len(node_rows) >= max_nodes or len(edge_rows) >= max_edges,
        }
    except Exception:
        return degraded


def _main() -> None:  # pragma: no cover - operational entry point
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="Neo4j graph sync utilities.")
    parser.add_argument("--rebuild", action="store_true", help="full rebuild from PostgreSQL")
    args = parser.parse_args()

    async def run() -> None:
        from alatris.core.db import get_sessionmaker

        async with get_sessionmaker()() as session:
            if args.rebuild:
                print(f"rebuilt {await rebuild_graph(session)} nodes")
            else:
                print(await reconcile_graph(session))

    asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    _main()
