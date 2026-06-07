"""Entity-aware retrieval support (Phase 3 §2.7).

Resolves entity mentions in a question through aliases + the entities table (not
just text match) and builds a compact 1-hop facts block from PostgreSQL — the
Neo4j-equivalent that works without a graph ("Rajesh Kumar appears in 2 emails;
Apex Capital is a buyer in this deal, status term_sheet_received"). When Neo4j is
enabled the same block can be sourced from the graph; PostgreSQL is the fallback
and the source of truth.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.links import ItemEntityLink

_MAX_ENTITIES = 4
_ITEM_TYPE_LABELS = {"email": "email", "transcript": "transcript", "document": "document"}


async def resolve_question_entities(session: AsyncSession, question: str) -> list[Entity]:
    """Find entities mentioned in the question via name/alias (case-insensitive)."""
    q = f" {question.lower()} "
    entities = (
        (await session.execute(select(Entity).where(Entity.entity_type.in_(("person", "company")))))
        .scalars()
        .all()
    )
    alias_rows = (
        await session.execute(select(EntityAlias.entity_id, EntityAlias.alias_text))
    ).all()
    aliases_by_entity: dict[uuid.UUID, list[str]] = {}
    for entity_id, alias_text in alias_rows:
        aliases_by_entity.setdefault(entity_id, []).append(alias_text)

    matched: list[Entity] = []
    for entity in entities:
        names = [entity.name, *aliases_by_entity.get(entity.id, [])]
        if any(name and f" {name.lower()} " in q for name in names):
            matched.append(entity)
        elif any(name and len(name) > 3 and name.lower() in q for name in names):
            matched.append(entity)
    return matched[:_MAX_ENTITIES]


async def _link_counts(session: AsyncSession, entity_id: uuid.UUID) -> dict[str, int]:
    from alatris.models.item import Item

    stmt = (
        select(Item.item_type, func.count())
        .join(ItemEntityLink, ItemEntityLink.item_id == Item.id)
        .where(ItemEntityLink.entity_id == entity_id)
        .group_by(Item.item_type)
    )
    return {row[0]: int(row[1]) for row in (await session.execute(stmt)).all()}


async def build_facts_block(
    session: AsyncSession, entities: list[Entity], deal_id: uuid.UUID
) -> str | None:
    """Compact 1-hop facts for the resolved entities (or None if nothing useful)."""
    deal = await session.get(Entity, deal_id)
    active_buyers = {
        b.get("entity_id"): b
        for b in ((deal.entity_metadata or {}).get("active_buyers", []) if deal else [])
    }

    facts: list[str] = []
    for entity in entities:
        counts = await _link_counts(session, entity.id)
        parts = [
            f"{count} {_ITEM_TYPE_LABELS.get(item_type, item_type)}{'' if count == 1 else 's'}"
            for item_type, count in sorted(counts.items())
        ]
        buyer = active_buyers.get(str(entity.id))
        descriptor = f"{entity.name} ({entity.entity_type})"
        clauses: list[str] = []
        if buyer:
            clauses.append(f"buyer in this deal, status {buyer.get('status', 'unknown')}")
        if parts:
            clauses.append("appears in " + ", ".join(parts))
        if clauses:
            facts.append(f"{descriptor} — {'; '.join(clauses)}.")

    return " ".join(facts) if facts else None
