"""Answer generation under the answer rules (Master §4.2 step 5, LLD §6).

Rules enforced here: cite every factual line as ``[chunk:<id>]``; prefer primary
over secondary and flag conflicts; state known gaps; compare, never recommend; say
so plainly when the context cannot answer.

Phase 2 ships a deterministic composer that grounds every line in a retrieved chunk
and streams it token-by-token. The gateway ``answer`` route (a quality-tier model)
is the seam that replaces ``compose_answer`` later; the streaming contract and the
citation events stay the same.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from alatris.retrieval.context import ContextAssembly, ContextBlock
from alatris.retrieval.intent import Intent

_MAX_CITED = 5
_SNIPPET_CHARS = 220

_LEAD_BY_INTENT: dict[Intent, str] = {
    "lookup": "Based on the indexed sources:",
    "comparison": "Comparing what the indexed sources show:",
    "timeline": "From the indexed sources, in time order:",
    "synthesis": "Summary from the indexed sources:",
}


def _snippet(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) <= _SNIPPET_CHARS:
        return collapsed
    return collapsed[:_SNIPPET_CHARS].rstrip() + "…"


def compose_answer(
    question: str, assembly: ContextAssembly, intent: Intent
) -> tuple[str, list[ContextBlock]]:
    """Build the grounded answer text and the list of blocks it cites."""
    if not assembly.blocks:
        return (
            "I couldn't find anything in this deal's indexed content to answer that. "
            "Try uploading the relevant documents, or rephrasing the question.",
            [],
        )

    # Primary sources first, then by original (reranked) order.
    ordered = sorted(assembly.blocks, key=lambda b: 0 if b.data_layer == "primary" else 1)
    cited = ordered[:_MAX_CITED]

    lines = [_LEAD_BY_INTENT[intent]]
    for block in cited:
        tag = "primary" if block.data_layer == "primary" else "secondary"
        lines.append(f"- {_snippet(block.text)} [chunk:{block.chunk_id}] ({tag}: {block.label})")

    if assembly.has_primary and assembly.has_secondary:
        lines.append(
            "Note: both primary and secondary sources matched; where they conflict, "
            "the primary deal-team source takes precedence."
        )
    for gap in assembly.gaps:
        lines.append(f"Gap: {gap}")

    return "\n".join(lines), cited


async def generate_answer(
    question: str, assembly: ContextAssembly, intent: Intent
) -> AsyncIterator[dict[str, Any]]:
    """Yield SSE-ready events: ``token`` (streamed text), then ``citation`` per
    cited chunk, then a final ``done``.
    """
    text, cited = compose_answer(question, assembly, intent)

    # Stream the text as tokens (word + trailing whitespace preserved).
    for token in re.findall(r"\S+\s*", text):
        yield {"type": "token", "text": token}

    for block in cited:
        yield {
            "type": "citation",
            "chunk_id": block.chunk_id,
            "item_id": block.item_id,
            "label": block.label,
            "data_layer": block.data_layer,
            "snippet": _snippet(block.text),
        }

    yield {"type": "done"}
