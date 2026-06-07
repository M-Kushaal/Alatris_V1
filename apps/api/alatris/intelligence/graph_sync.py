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

from typing import Any, Protocol

from alatris.core.config import get_settings

# MERGE an entity node by its PostgreSQL id.
ENTITY_CYPHER = "MERGE (e:Entity {pg_id: $pg_id}) SET e.name = $name, e.type = $type"

# MERGE a co-occurrence edge, incrementing its weight each time the pair is seen.
CO_OCCURS_CYPHER = (
    "MERGE (a:Entity {pg_id: $a}) "
    "MERGE (b:Entity {pg_id: $b}) "
    "MERGE (a)-[r:CO_OCCURS]->(b) "
    "SET r.weight = coalesce(r.weight, 0) + 1, r.last_seen = $last_seen"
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


def _connect() -> GraphSync | None:
    """Return a GraphSync if Neo4j is enabled and reachable, else None."""
    settings = get_settings()
    if not settings.neo4j_enabled:
        return None
    try:  # pragma: no cover - requires a live Neo4j (compose 'intelligence' profile)
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(settings.neo4j_uri)
        session = driver.session()
        return GraphSync(session)
    except Exception:
        return None


def sync_entity(*, pg_id: str, name: str, entity_type: str) -> None:
    """Best-effort entity node sync; no-op when Neo4j is off/unreachable."""
    graph = _connect()
    if graph is None:
        return
    try:  # pragma: no cover - requires live Neo4j
        graph.sync_entity(pg_id=pg_id, name=name, entity_type=entity_type)
    except Exception:
        return  # Neo4j down degrades silently; PostgreSQL remains truth.
