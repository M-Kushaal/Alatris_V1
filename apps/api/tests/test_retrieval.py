"""Unit tests for retrieval building blocks (intent, vector search, rerank, answer)."""

from __future__ import annotations

from alatris.core.vectors import InMemoryVectorStore, VectorPoint
from alatris.pipeline.embed import embed_text
from alatris.retrieval.answer import compose_answer
from alatris.retrieval.context import assemble_context
from alatris.retrieval.intent import classify_intent
from alatris.retrieval.rerank import rerank
from alatris.retrieval.retrieve import RetrievedChunk


def test_classify_intent() -> None:
    assert classify_intent("Compare the buyer offers") == "comparison"
    assert classify_intent("What price did each buyer offer?") == "comparison"
    assert classify_intent("Give me a timeline of the process") == "timeline"
    assert classify_intent("Summarize the diligence call") == "synthesis"
    assert classify_intent("What is the escrow amount?") == "lookup"


def test_in_memory_search_ranks_and_filters() -> None:
    store = InMemoryVectorStore()
    store.upsert(
        [
            VectorPoint(
                "c1",
                embed_text("the purchase price is $100m"),
                {"deal_ids": ["d1"], "item_type": "document", "data_layer": "primary"},
            ),
            VectorPoint(
                "c2",
                embed_text("exclusivity period is sixty days"),
                {"deal_ids": ["d1"], "item_type": "document", "data_layer": "primary"},
            ),
            VectorPoint(
                "c3",
                embed_text("unrelated content from another deal"),
                {"deal_ids": ["d2"], "item_type": "document", "data_layer": "primary"},
            ),
        ]
    )
    hits = store.search(embed_text("what is the purchase price"), deal_id="d1", limit=5)
    assert hits  # at least one hit within the deal
    assert all(h.payload["deal_ids"] == ["d1"] for h in hits)  # d2 filtered out
    assert hits[0].id == "c1"  # price chunk ranks first


def test_in_memory_entity_id_filter() -> None:
    """search(entity_ids=...) keeps only chunks whose payload entity_ids overlap."""
    store = InMemoryVectorStore()
    store.upsert(
        [
            VectorPoint("c1", embed_text("alpha"), {"deal_ids": ["d1"], "entity_ids": ["e1"]}),
            VectorPoint("c2", embed_text("alpha"), {"deal_ids": ["d1"], "entity_ids": ["e2"]}),
            VectorPoint("c3", embed_text("alpha"), {"deal_ids": ["d1"], "entity_ids": []}),
        ]
    )
    scoped = store.search(embed_text("alpha"), deal_id="d1", entity_ids=["e1"])
    assert {h.id for h in scoped} == {"c1"}
    # No entity filter returns all three chunks in the deal.
    unscoped = store.search(embed_text("alpha"), deal_id="d1")
    assert {h.id for h in unscoped} == {"c1", "c2", "c3"}


def _chunk(chunk_id: str, text: str, layer: str = "primary") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        item_id=f"item-{chunk_id}",
        text=text,
        section_path=None,
        item_type="document",
        sub_type="term_sheet",
        data_layer=layer,
        file_name=f"{chunk_id}.txt",
        item_ts=None,
        score=0.5,
    )


def test_rerank_prefers_lexical_overlap_and_primary() -> None:
    chunks = [
        _chunk("a", "completely unrelated boilerplate text"),
        _chunk("b", "the purchase price offered was one hundred million"),
    ]
    ranked = rerank("what purchase price was offered", chunks)
    assert ranked[0].chunk_id == "b"


def test_compose_answer_cites_every_line() -> None:
    assembly = assemble_context(
        [
            _chunk("a", "Buyer Apex offered a purchase price of $100m."),
            _chunk("b", "Buyer Orion offered a purchase price of $120m."),
        ]
    )
    text, cited = compose_answer("what price did each buyer offer", assembly, "comparison")
    assert "[chunk:a]" in text
    assert "[chunk:b]" in text
    assert len(cited) == 2


def test_compose_answer_flags_gap_when_only_secondary() -> None:
    assembly = assemble_context([_chunk("r", "Analyst estimate of value.", layer="secondary")])
    assert assembly.gaps  # gap recorded
    text, _ = compose_answer("what is the value", assembly, "lookup")
    assert "Gap:" in text


def test_compose_answer_handles_empty_context() -> None:
    assembly = assemble_context([])
    text, cited = compose_answer("anything", assembly, "lookup")
    assert cited == []
    assert "couldn't find" in text.lower()
