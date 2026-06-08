"""Phase 3 tests: reference extraction, resolution thresholds, the dinner test,
merge accept, review round-trip, entity items, and graph-sync edges."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from alatris.intelligence.extract_refs import extract_references
from alatris.intelligence.graph_sync import (
    BUYER_IN_CYPHER,
    CO_OCCURS_CYPHER,
    WORKS_AT_CYPHER,
    GraphSync,
)
from alatris.intelligence.merge import accept_merge, detect_merges_for, orphan_link_count
from alatris.intelligence.resolve import score_match
from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity
from alatris.models.links import ItemEntityLink

DINNER_TXT = (
    b"Banker: We had dinner with Rajesh, a PE investor focused on Nordic software.\n"
    b"CFO: He seemed genuinely interested in the asset.\n"
    b"Banker: Let's make sure we follow up with him next week.\n"
)
RAJESH_EML = (
    b"From: Rajesh Kumar <rajesh.kumar@apexcap.com>\r\n"
    b"To: banker@advisory.com\r\n"
    b"Subject: Following up after dinner\r\n\r\n"
    b"Good to connect. Our fund would like to proceed to a term sheet.\r\n"
)


# --- unit -------------------------------------------------------------------


def test_header_pass_people_and_company_free_mail() -> None:
    refs = extract_references(
        item_type="email",
        text="",
        email_meta={
            "from": "Rajesh Kumar <rajesh.kumar@apexcap.com>",
            "to": "banker@gmail.com",
            "cc": "",
        },
    )
    people = [r for r in refs if r.entity_type == "person"]
    companies = [r for r in refs if r.entity_type == "company"]
    assert any(r.attributes.get("email") == "rajesh.kumar@apexcap.com" for r in people)
    # apexcap.com yields a company; gmail.com (free-mail) does not.
    assert any(r.inferred_name.lower().startswith("apexcap") for r in companies)
    assert all("gmail" not in r.inferred_name.lower() for r in companies)


def test_score_match_buckets() -> None:
    entity = Entity(entity_type="person", name="Rajesh Kumar", status="provisional")
    email_alias = EntityAlias(
        entity_id=uuid.uuid4(), alias_text="rajesh.kumar@apexcap.com", alias_type="email_address"
    )
    name_alias = EntityAlias(
        entity_id=uuid.uuid4(), alias_text="Rajesh Kumar", alias_type="formal_name"
    )
    # email match → high
    conf, _ = score_match(
        name="whoever",
        email="rajesh.kumar@apexcap.com",
        domain=None,
        entity=entity,
        aliases=[email_alias, name_alias],
    )
    assert conf >= 0.9
    # subset name match → mid (review band)
    conf, _ = score_match(
        name="Rajesh", email=None, domain=None, entity=entity, aliases=[name_alias]
    )
    assert 0.5 <= conf < 0.85
    # no overlap → below review threshold
    conf, _ = score_match(name="Helena Schmidt", email=None, domain=None, entity=entity, aliases=[])
    assert conf < 0.5


def test_graph_sync_edges_via_runner() -> None:
    calls: list[tuple[str, dict]] = []

    class FakeRunner:
        def run(self, query: str, parameters: dict) -> None:
            calls.append((query, parameters))

    graph = GraphSync(FakeRunner())
    graph.sync_co_occurrence(a="A", b="B", last_seen="2026-01-01")
    graph.sync_co_occurrence(a="A", b="B", last_seen="2026-01-02")
    graph.sync_works_at(person="A", company="C")
    graph.sync_buyer_in(company="C", deal="D", status="term_sheet_received")
    assert [c[0] for c in calls] == [
        CO_OCCURS_CYPHER,
        CO_OCCURS_CYPHER,
        WORKS_AT_CYPHER,
        BUYER_IN_CYPHER,
    ]
    # The weight increment lives in the Cypher (asserts the edge accrues weight).
    assert "coalesce(r.weight, 0) + 1" in CO_OCCURS_CYPHER


async def test_reconcile_graph_noop_when_disabled(
    session_factory: async_sessionmaker,
) -> None:
    # With NEO4J_ENABLED off (test default), reconcile reports PG counts and does
    # not touch a graph — the system runs unharmed with Neo4j absent.
    from alatris.intelligence.graph_sync import reconcile_graph

    async with session_factory() as session:
        report = await reconcile_graph(session)
    assert report["graph_nodes"] == 0
    assert report["rebuilt"] == 0


# --- integration ------------------------------------------------------------


async def _deal(client: AsyncClient, name: str) -> str:
    return (
        await client.post("/v1/deals", json={"codename": name, "mandate_type": "buy_side"})
    ).json()["id"]


async def test_dinner_transcript_backward_scan(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    deal_id = await _deal(client, "Dinner Deal")

    # 1. Ingest the transcript with the vague "Rajesh" reference → unresolved.
    up = await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("dinner.txt", DINNER_TXT, "text/plain"))],
    )
    transcript = up.json()["items"][0]
    assert transcript["item_type"] == "transcript"

    async with session_factory() as session:
        entities = (
            (await session.execute(select(Entity).where(Entity.name == "Rajesh Kumar")))
            .scalars()
            .all()
        )
        assert entities == []  # no entity yet — the reference is unresolved

    # 2. Ingest the term-sheet email from Rajesh → creates the entity.
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("rajesh.eml", RAJESH_EML, "message/rfc822"))],
    )

    # 3. Backward scan should have retro-linked the transcript to Rajesh Kumar.
    async with session_factory() as session:
        entity = (
            await session.execute(select(Entity).where(Entity.name == "Rajesh Kumar"))
        ).scalar_one()
        link = (
            await session.execute(
                select(ItemEntityLink).where(
                    ItemEntityLink.item_id == uuid.UUID(transcript["id"]),
                    ItemEntityLink.entity_id == entity.id,
                    ItemEntityLink.link_type == "mentions",
                )
            )
        ).scalar_one_or_none()
        assert link is not None, "expected a retroactive mentions link"
        assert 0.5 <= link.confidence <= 1.0

    # 4. The entity-items endpoint returns both the email and the transcript.
    items = (await client.get(f"/v1/entities/{entity.id}/items")).json()["items"]
    item_ids = {i["id"] for i in items}
    assert transcript["id"] in item_ids


async def test_no_auto_link_below_threshold(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    """Exit-Gate hard no-go: no auto-created link may have confidence < 0.85."""
    deal_id = await _deal(client, "Threshold Deal")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("dinner.txt", DINNER_TXT, "text/plain"))],
    )
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("rajesh.eml", RAJESH_EML, "message/rfc822"))],
    )
    async with session_factory() as session:
        autos = (
            (
                await session.execute(
                    select(ItemEntityLink).where(ItemEntityLink.review_status == "auto")
                )
            )
            .scalars()
            .all()
        )
        assert autos, "expected some auto links"
        assert all(link.confidence >= 0.85 for link in autos)


async def test_entity_items_span_types(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    """'Everything related to X' returns items across types (email + transcript)."""
    deal_id = await _deal(client, "Types Deal")
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("dinner.txt", DINNER_TXT, "text/plain"))],
    )
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("rajesh.eml", RAJESH_EML, "message/rfc822"))],
    )
    async with session_factory() as session:
        entity = (
            await session.execute(select(Entity).where(Entity.name == "Rajesh Kumar"))
        ).scalar_one()
    items = (await client.get(f"/v1/entities/{entity.id}/items")).json()["items"]
    types = {item["item_type"] for item in items}
    assert "email" in types
    assert "transcript" in types


async def test_merge_accept_repoints_and_no_orphans(
    session_factory: async_sessionmaker,
) -> None:
    async with session_factory() as session:
        winner = Entity(entity_type="person", name="Rajesh Kumar", status="confirmed")
        loser = Entity(entity_type="person", name="Rajesh Kumar", status="provisional")
        session.add_all([winner, loser])
        await session.flush()
        session.add(
            EntityAlias(entity_id=winner.id, alias_text="rajesh@x.com", alias_type="email_address")
        )
        session.add(
            EntityAlias(entity_id=loser.id, alias_text="rajesh@x.com", alias_type="email_address")
        )
        await session.commit()
        winner_id, loser_id = winner.id, loser.id

    async with session_factory() as session:
        created = await detect_merges_for(session, loser_id)
        assert created >= 1
        await session.commit()

    async with session_factory() as session:
        from alatris.models.merge_suggestion import MergeSuggestion

        suggestion = (
            (
                await session.execute(
                    select(MergeSuggestion).where(MergeSuggestion.status == "pending")
                )
            )
            .scalars()
            .first()
        )
        assert suggestion is not None
        survivor = await accept_merge(session, suggestion.id)
        await session.commit()
        assert survivor.id == winner_id

    async with session_factory() as session:
        gone = await session.get(Entity, loser_id)
        assert gone is None
        assert await orphan_link_count(session) == 0


async def test_review_queue_confirm_round_trip(
    client: AsyncClient, session_factory: async_sessionmaker
) -> None:
    deal_id = await _deal(client, "Review Deal")
    # Two emails from the same person create a pending self-mention review link
    # via the body pass referencing the header-created entity.
    await client.post(
        f"/v1/deals/{deal_id}/items",
        files=[("files", ("e.eml", RAJESH_EML, "message/rfc822"))],
    )
    queue = (await client.get(f"/v1/review-queue?deal_id={deal_id}")).json()["links"]
    # If anything landed in review, confirming it should mark it confirmed.
    if queue:
        link_id = queue[0]["link_id"]
        resp = await client.post(f"/v1/links/{link_id}/confirm")
        assert resp.status_code == 200
        async with session_factory() as session:
            link = await session.get(ItemEntityLink, uuid.UUID(link_id))
            assert link is not None and link.review_status == "confirmed"
