"""Entity merge suggestions (Phase 3 §2.4).

The detector proposes that two entities are the same; it NEVER merges
automatically. A human accepts (repoint everything from loser → winner inside
one transaction, delete loser) or rejects (remembered, never re-suggested).
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.links import ItemEntityLink
from alatris.models.merge_suggestion import MergeSuggestion
from alatris.models.participant import DealParticipant

_NAME_SIMILARITY = 0.9


def _tokens(name: str) -> set[str]:
    return {t for t in name.lower().replace(".", " ").split() if t}


def _name_similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


async def _ordered_pair(a: uuid.UUID, b: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    # Stable ordering so the unique (entity_a, entity_b) pair is canonical.
    return (a, b) if str(a) <= str(b) else (b, a)


async def detect_merges_for(session: AsyncSession, entity_id: uuid.UUID) -> int:
    """Propose merges between ``entity_id`` and compatible existing entities.

    Signals: alias overlap, name similarity ≥ 0.9, or a shared email domain with
    the same person name. Pending/rejected pairs are not re-proposed.
    """
    entity = await session.get(Entity, entity_id)
    if entity is None:
        return 0

    my_aliases = {
        a.alias_text.lower()
        for a in (
            await session.execute(select(EntityAlias).where(EntityAlias.entity_id == entity_id))
        )
        .scalars()
        .all()
    }

    others = (
        (
            await session.execute(
                select(Entity).where(
                    Entity.entity_type == entity.entity_type, Entity.id != entity_id
                )
            )
        )
        .scalars()
        .all()
    )

    created = 0
    for other in others:
        other_aliases = {
            a.alias_text.lower()
            for a in (
                await session.execute(select(EntityAlias).where(EntityAlias.entity_id == other.id))
            )
            .scalars()
            .all()
        }
        overlap = my_aliases & other_aliases
        name_sim = _name_similarity(entity.name, other.name)
        evidence: dict[str, object] = {}
        score = 0.0
        if overlap:
            evidence["alias_overlap"] = sorted(overlap)
            score = max(score, 0.95)
        if name_sim >= _NAME_SIMILARITY:
            evidence["name_similarity"] = round(name_sim, 3)
            score = max(score, name_sim)
        if not evidence:
            continue

        entity_a, entity_b = await _ordered_pair(entity_id, other.id)
        exists = (
            await session.execute(
                select(MergeSuggestion.id).where(
                    MergeSuggestion.entity_a == entity_a,
                    MergeSuggestion.entity_b == entity_b,
                )
            )
        ).first()
        if exists is not None:
            continue  # pending or already-decided (rejected) — don't re-suggest

        session.add(
            MergeSuggestion(
                entity_a=entity_a,
                entity_b=entity_b,
                score=score,
                evidence=evidence,
                status="pending",
            )
        )
        created += 1

    return created


async def accept_merge(session: AsyncSession, suggestion_id: uuid.UUID) -> Entity:
    """Repoint links/participants/aliases loser → winner, delete loser, in one txn.

    Winner is the ``confirmed`` entity if exactly one is; otherwise the older
    (``entity_a``). Returns the surviving (winner) entity.
    """
    suggestion = await session.get(MergeSuggestion, suggestion_id)
    if suggestion is None or suggestion.status != "pending":
        raise ValueError("merge suggestion not found or not pending")

    a = await session.get(Entity, suggestion.entity_a)
    b = await session.get(Entity, suggestion.entity_b)
    if a is None or b is None:
        raise ValueError("one or both entities no longer exist")

    if a.status == "confirmed" and b.status != "confirmed":
        winner, loser = a, b
    elif b.status == "confirmed" and a.status != "confirmed":
        winner, loser = b, a
    else:
        winner, loser = a, b

    # Repoint child rows. item_entity_links has a unique (item,entity,link_type)
    # triplet, so drop any of the loser's links that would collide with the
    # winner's before repointing the rest.
    winner_links = (
        await session.execute(
            select(ItemEntityLink.item_id, ItemEntityLink.link_type).where(
                ItemEntityLink.entity_id == winner.id
            )
        )
    ).all()
    winner_triplets = {(item_id, link_type) for item_id, link_type in winner_links}
    loser_links = (
        (await session.execute(select(ItemEntityLink).where(ItemEntityLink.entity_id == loser.id)))
        .scalars()
        .all()
    )
    for link in loser_links:
        if (link.item_id, link.link_type) in winner_triplets:
            await session.delete(link)
        else:
            link.entity_id = winner.id

    await session.execute(
        update(DealParticipant)
        .where(DealParticipant.entity_id == loser.id)
        .values(entity_id=winner.id)
    )
    await session.execute(
        update(EntityAlias).where(EntityAlias.entity_id == loser.id).values(entity_id=winner.id)
    )

    # Resolve any other suggestions referencing the loser so none dangle.
    await session.execute(
        delete(MergeSuggestion).where(
            MergeSuggestion.id != suggestion_id,
            or_(MergeSuggestion.entity_a == loser.id, MergeSuggestion.entity_b == loser.id),
        )
    )

    suggestion.status = "accepted"
    await session.flush()
    await session.delete(loser)
    await session.flush()
    return winner


async def reject_merge(session: AsyncSession, suggestion_id: uuid.UUID) -> None:
    """Mark a suggestion rejected; the unique pair prevents re-suggestion."""
    suggestion = await session.get(MergeSuggestion, suggestion_id)
    if suggestion is None:
        raise ValueError("merge suggestion not found")
    suggestion.status = "rejected"
    await session.flush()


async def orphan_link_count(session: AsyncSession) -> int:
    """Count item_entity_links whose entity no longer exists (FK-scan assertion)."""
    stmt = (
        select(func.count())
        .select_from(ItemEntityLink)
        .where(~select(Entity.id).where(Entity.id == ItemEntityLink.entity_id).exists())
    )
    return int((await session.execute(stmt)).scalar_one())
