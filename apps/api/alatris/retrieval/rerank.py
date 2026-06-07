"""Reranking: reorder retrieved chunks before context assembly (Master §4.2 step 3).

Phase 2 uses a deterministic blend of the vector score and lexical overlap with the
question, plus a small primary-data preference. The gateway ``rerank`` route (e.g.
Cohere Rerank) is the seam for a real reranker later.
"""

from __future__ import annotations

import re

from alatris.retrieval.retrieve import RetrievedChunk

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_VECTOR_WEIGHT = 0.6
_LEXICAL_WEIGHT = 0.4
_PRIMARY_BONUS = 0.05


def _tokens(text: str) -> set[str]:
    return {match.lower() for match in _TOKEN_RE.findall(text)}


def _lexical_overlap(question_tokens: set[str], text: str) -> float:
    if not question_tokens:
        return 0.0
    text_tokens = _tokens(text)
    if not text_tokens:
        return 0.0
    return len(question_tokens & text_tokens) / len(question_tokens)


def rerank(
    question: str,
    chunks: list[RetrievedChunk],
    *,
    top_k: int = 8,
) -> list[RetrievedChunk]:
    """Return the ``top_k`` chunks reordered by a blended relevance score."""
    question_tokens = _tokens(question)
    for chunk in chunks:
        lexical = _lexical_overlap(question_tokens, chunk.text)
        primary_bonus = _PRIMARY_BONUS if chunk.data_layer == "primary" else 0.0
        chunk.score = _VECTOR_WEIGHT * chunk.score + _LEXICAL_WEIGHT * lexical + primary_bonus
    chunks.sort(key=lambda chunk: chunk.score, reverse=True)
    return chunks[:top_k]
