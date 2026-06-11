"""Entity resolution (Phase 3 §2.2).

For each extracted reference: gather candidate entities (alias match + embedding
similarity), score the best match, then route by confidence:

- ``> 0.85``      → create link ``review_status='auto'``
- ``0.5 – 0.85``  → create link ``review_status='pending_review'``
- ``< 0.5``       → no link; if the reference is rich, create a *provisional*
  entity and link it; otherwise leave it unresolved (pushed to the ``refs``
  vector collection for a later backward scan).

The scoring here is a deterministic stand-in; the gateway ``resolve`` route is
the seam for a real model. Confirmed/auto resolutions learn aliases.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.core.gateway import Route, get_gateway
from alatris.core.vectors import VectorPoint, VectorStore, get_ref_vector_store
from alatris.intelligence.extract_refs import Reference
from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.links import ItemEntityLink
from alatris.pipeline.embed import embed_text, embed_texts
from alatris.prompts.resolve import RESOLVE_SYSTEM

# Confidence thresholds (config-overridable later; defaults fixed by the spec).
AUTO_THRESHOLD = 0.85
REVIEW_THRESHOLD = 0.5

LINK_TYPE_BY_RELATIONSHIP = {
    "author": "sent_by",
    "recipient": "sent_to",
    "mentions": "mentions",
}

_TOKEN = str  # readability alias


@dataclass
class ResolveResult:
    """Outcome of resolving one item's references."""

    created_entity_ids: list[str] = field(default_factory=list)
    links_created: int = 0
    unresolved: int = 0
    resolved_refs: list[dict[str, object]] = field(default_factory=list)


def _tokens(name: str) -> set[_TOKEN]:
    return {t for t in name.lower().replace(".", " ").split() if t}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return 0.0 if na == 0.0 or nb == 0.0 else dot / (na * nb)


def score_match(
    *,
    name: str,
    email: str | None,
    domain: str | None,
    entity: Entity,
    aliases: list[EntityAlias],
) -> tuple[float, str]:
    """Deterministic match score between a reference and a candidate entity."""
    email_aliases = {a.alias_text.lower() for a in aliases if a.alias_type == "email_address"}
    domain_aliases = {a.alias_text.lower() for a in aliases if a.alias_type == "email_domain"}

    if email and email.lower() in email_aliases:
        return 0.95, "email matches a known address"
    if domain and domain.lower() in domain_aliases:
        return 0.6, "shared email domain"

    ref_tokens = _tokens(name)
    entity_tokens = _tokens(entity.name)
    for alias in aliases:
        if alias.alias_type in ("formal_name", "informal"):
            entity_tokens |= _tokens(alias.alias_text)
    if not ref_tokens or not entity_tokens:
        return 0.2, "insufficient name overlap"

    if ref_tokens == entity_tokens:
        return 0.9, "exact name match"
    shared = ref_tokens & entity_tokens
    if shared and (ref_tokens <= entity_tokens or entity_tokens <= ref_tokens):
        return 0.65, "partial name match (subset)"
    if shared:
        return 0.55, "shared name token"
    return 0.2, "no name overlap"


def _resolve_paid(
    ref: Reference,
    candidates: list[Entity],
    alias_map: dict[uuid.UUID, list[EntityAlias]],
) -> tuple[float, Entity | None, str]:
    """Adjudicate ``ref`` against the shortlisted ``candidates`` via the model.

    ``score_match`` (in :func:`_candidate_entities`) already produced the
    embedding/alias shortlist; the model only picks among those candidates and
    returns ``{entity_id, confidence}``. The result is mapped into the SAME
    ``(confidence, entity, reason)`` tuple the deterministic loop produces, so the
    downstream confidence-routing thresholds are untouched. Defensive on missing
    keys; falls back to "no candidates" when nothing usable comes back.
    """
    if not candidates:
        return (0.0, None, "no candidates")

    by_id = {str(c.id): c for c in candidates}
    lines: list[str] = []
    for candidate in candidates:
        aliases = alias_map.get(candidate.id, [])
        alias_text = ", ".join(a.alias_text for a in aliases) or "(none)"
        lines.append(
            f"- id={candidate.id} | type={candidate.entity_type} | "
            f"name={candidate.name} | aliases: {alias_text}"
        )
    ref_email = ref.attributes.get("email") or "(none)"
    ref_domain = ref.attributes.get("domain") or ref.attributes.get("company") or "(none)"
    prompt = (
        "REFERENCE:\n"
        f"name: {ref.inferred_name}\n"
        f"raw_text: {ref.raw_text}\n"
        f"type: {ref.entity_type}\n"
        f"email: {ref_email}\n"
        f"domain: {ref_domain}\n"
        f"context: {ref.quote_context}\n\n"
        "CANDIDATE ENTITIES:\n" + "\n".join(lines)
    )

    data: Any = get_gateway().complete_json(Route.RESOLVE, RESOLVE_SYSTEM, prompt)
    if not isinstance(data, dict):
        return (0.0, None, "no candidates")

    entity_id = data.get("entity_id")
    matched = by_id.get(str(entity_id)) if entity_id is not None else None
    if matched is None:
        return (0.0, None, "model: no confident match")

    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    reason = str(data.get("reason") or "model resolution")
    return (confidence, matched, reason)


async def _aliases_for(
    session: AsyncSession, entity_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[EntityAlias]]:
    if not entity_ids:
        return {}
    rows = (
        (await session.execute(select(EntityAlias).where(EntityAlias.entity_id.in_(entity_ids))))
        .scalars()
        .all()
    )
    grouped: dict[uuid.UUID, list[EntityAlias]] = {}
    for alias in rows:
        grouped.setdefault(alias.entity_id, []).append(alias)
    return grouped


async def _candidate_entities(session: AsyncSession, ref: Reference) -> list[Entity]:
    """Alias-matched + embedding-nearest candidate entities (people/companies)."""
    email = ref.attributes.get("email")
    domain = ref.attributes.get("domain") or ref.attributes.get("company")
    match_texts = {ref.inferred_name.lower()}
    if email:
        match_texts.add(email.lower())
    if domain:
        match_texts.add(domain.lower())

    alias_hits = (
        (
            await session.execute(
                select(EntityAlias.entity_id).where(
                    func.lower(EntityAlias.alias_text).in_(match_texts)
                )
            )
        )
        .scalars()
        .all()
    )

    entities = (
        (await session.execute(select(Entity).where(Entity.entity_type.in_(("person", "company")))))
        .scalars()
        .all()
    )

    ref_vec = embed_text(ref.embed_text())
    aliases = await _aliases_for(session, [e.id for e in entities])
    # Batch the per-entity profile embeddings into one call (mock yields the same
    # vectors as a per-entity loop; paid collapses N+1 round-trips to two).
    profiles = [
        entity.name + " " + " ".join(a.alias_text for a in aliases.get(entity.id, []))
        for entity in entities
    ]
    profile_vecs = embed_texts(profiles)
    scored: list[tuple[float, Entity]] = []
    for entity, profile_vec in zip(entities, profile_vecs, strict=True):
        sim = _cosine(ref_vec, profile_vec)
        boost = 1.0 if entity.id in alias_hits else 0.0
        scored.append((sim + boost, entity))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entity for score, entity in scored[:5] if score > 0.1]


def _is_rich(ref: Reference) -> bool:
    """Enough attributes to justify creating a new entity (precision guard)."""
    if ref.attributes.get("email"):
        return True
    if ref.entity_type == "company" and ref.attributes.get("domain"):
        return True
    multi_token = len(_tokens(ref.inferred_name)) >= 2
    return multi_token and bool(ref.attributes.get("role") or ref.attributes.get("company"))


async def _ensure_link(
    session: AsyncSession,
    item_id: uuid.UUID,
    entity_id: uuid.UUID,
    link_type: str,
    confidence: float,
    review_status: str,
) -> bool:
    # Guard against a duplicate already pending in this unit of work — two refs can
    # resolve to the same entity with the same link_type (e.g. an entity mentioned
    # twice), and the SELECT below won't see not-yet-flushed adds, so without this
    # the batch flush would violate the (item, entity, link_type) unique constraint.
    for pending in session.new:
        if (
            isinstance(pending, ItemEntityLink)
            and pending.item_id == item_id
            and pending.entity_id == entity_id
            and pending.link_type == link_type
        ):
            return False
    existing = (
        await session.execute(
            select(ItemEntityLink).where(
                ItemEntityLink.item_id == item_id,
                ItemEntityLink.entity_id == entity_id,
                ItemEntityLink.link_type == link_type,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False
    session.add(
        ItemEntityLink(
            item_id=item_id,
            entity_id=entity_id,
            link_type=link_type,
            confidence=confidence,
            review_status=review_status,
        )
    )
    return True


async def _add_alias(
    session: AsyncSession, entity_id: uuid.UUID, text: str, alias_type: str
) -> None:
    text = text.strip()
    if not text:
        return
    exists = (
        await session.execute(
            select(EntityAlias.id).where(
                EntityAlias.entity_id == entity_id,
                func.lower(EntityAlias.alias_text) == text.lower(),
                EntityAlias.alias_type == alias_type,
            )
        )
    ).first()
    if exists is None:
        session.add(EntityAlias(entity_id=entity_id, alias_text=text, alias_type=alias_type))


async def _create_entity(session: AsyncSession, ref: Reference) -> Entity:
    entity = Entity(
        entity_type=ref.entity_type,
        name=ref.inferred_name,
        status="provisional",
        entity_metadata={k: v for k, v in ref.attributes.items() if v},
    )
    session.add(entity)
    await session.flush()
    await _add_alias(session, entity.id, ref.inferred_name, "formal_name")
    if ref.attributes.get("email"):
        await _add_alias(session, entity.id, ref.attributes["email"], "email_address")
    if ref.attributes.get("domain"):
        await _add_alias(session, entity.id, ref.attributes["domain"], "email_domain")
    return entity


def _ref_payload(
    ref: Reference, item_id: uuid.UUID, deal_ids: list[uuid.UUID]
) -> dict[str, object]:
    return {
        "item_id": str(item_id),
        "ref_index": ref.ref_index,
        "entity_type": ref.entity_type,
        "deal_ids": [str(d) for d in deal_ids],
        "inferred_name": ref.inferred_name,
        "raw_text": ref.raw_text,
        "email": ref.attributes.get("email", ""),
        "domain": ref.attributes.get("domain", ""),
        "relationship": ref.relationship,
    }


async def resolve_item_references(
    session: AsyncSession,
    item_id: uuid.UUID,
    refs: list[Reference],
    deal_ids: list[uuid.UUID],
    *,
    ref_store: VectorStore | None = None,
) -> ResolveResult:
    """Resolve an item's references into links / provisional entities / refs."""
    ref_store = ref_store or get_ref_vector_store()
    result = ResolveResult()
    serialized: list[dict[str, object]] = []

    for ref in refs:
        record: dict[str, object] = {
            "ref_index": ref.ref_index,
            "raw_text": ref.raw_text,
            "inferred_name": ref.inferred_name,
            "entity_type": ref.entity_type,
            "relationship": ref.relationship,
            "attributes": ref.attributes,
            "quote_context": ref.quote_context,
            "resolved_entity_id": None,
        }
        link_type = LINK_TYPE_BY_RELATIONSHIP.get(ref.relationship, "mentions")

        candidates = await _candidate_entities(session, ref)
        alias_map = await _aliases_for(session, [c.id for c in candidates])
        best: tuple[float, Entity | None, str] = (0.0, None, "no candidates")
        if get_gateway().mode == "mock":
            for candidate in candidates:
                conf, reason = score_match(
                    name=ref.inferred_name,
                    email=ref.attributes.get("email"),
                    domain=ref.attributes.get("domain"),
                    entity=candidate,
                    aliases=alias_map.get(candidate.id, []),
                )
                if conf > best[0]:
                    best = (conf, candidate, reason)
        else:
            # Paid: score_match-built shortlist (in _candidate_entities) is
            # adjudicated by the model; result maps into the same routing tuple.
            best = _resolve_paid(ref, candidates, alias_map)

        confidence, matched, _reason = best

        if matched is not None and confidence >= AUTO_THRESHOLD:
            if await _ensure_link(session, item_id, matched.id, link_type, confidence, "auto"):
                result.links_created += 1
            await _learn_aliases(session, matched.id, ref)
            record["resolved_entity_id"] = str(matched.id)
        elif matched is not None and confidence >= REVIEW_THRESHOLD:
            if await _ensure_link(
                session, item_id, matched.id, link_type, confidence, "pending_review"
            ):
                result.links_created += 1
            record["resolved_entity_id"] = str(matched.id)
        elif _is_rich(ref):
            created = await _create_entity(session, ref)
            await _ensure_link(session, item_id, created.id, link_type, 0.9, "auto")
            result.links_created += 1
            result.created_entity_ids.append(str(created.id))
            record["resolved_entity_id"] = str(created.id)
        else:
            # Unresolved: keep it searchable for a future backward scan.
            ref_store.upsert(
                [
                    VectorPoint(
                        id=f"{item_id}:{ref.ref_index}",
                        vector=embed_text(ref.embed_text()),
                        payload=_ref_payload(ref, item_id, deal_ids),
                    )
                ]
            )
            result.unresolved += 1

        serialized.append(record)

    result.resolved_refs = serialized
    return result


async def _learn_aliases(session: AsyncSession, entity_id: uuid.UUID, ref: Reference) -> None:
    """Append novel aliases from a confirmed/auto resolution (alias learning)."""
    if ref.attributes.get("email"):
        await _add_alias(session, entity_id, ref.attributes["email"], "email_address")
    if ref.attributes.get("domain"):
        await _add_alias(session, entity_id, ref.attributes["domain"], "email_domain")
    if ref.inferred_name:
        await _add_alias(session, entity_id, ref.inferred_name, "informal")
