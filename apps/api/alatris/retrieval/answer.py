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

from alatris.retrieval.context import ContextAssembly, ContextBlock
from alatris.retrieval.intent import Intent

_MAX_CITED = 5
_SNIPPET_CHARS = 220
_CITATION_RE = re.compile(r"\[chunk:([0-9a-fA-F-]+)\]")
TOKEN_RE = re.compile(r"\S+\s*")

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
    question: str, assembly: ContextAssembly, intent: Intent, *, facts: str | None = None
) -> tuple[str, list[ContextBlock]]:
    """Build the grounded answer text and the list of blocks it cites.

    ``facts`` is an optional entity 1-hop facts block (Phase 3): it is rendered as
    a plain context line (not a cited claim) so it never counts as an uncited
    factual claim during validation.
    """
    if not assembly.blocks:
        empty = (
            "I couldn't find anything in this deal's indexed content to answer that. "
            "Try uploading the relevant documents, or rephrasing the question."
        )
        if facts:
            empty = f"Known facts: {facts}\n{empty}"
        return empty, []

    # Primary sources first, then by original (reranked) order.
    ordered = sorted(assembly.blocks, key=lambda b: 0 if b.data_layer == "primary" else 1)
    cited = ordered[:_MAX_CITED]

    lines = []
    if facts:
        lines.append(f"Known facts: {facts}")
    lines.append(_LEAD_BY_INTENT[intent])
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


def build_answer_prompt(
    question: str, assembly: ContextAssembly, intent: Intent, facts: str | None = None
) -> str:
    """Render retrieved context as a model-friendly prompt for the answer route.

    One line per context block, tagged with its chunk id and data layer, followed by
    any known facts, the gaps, and finally the question. This is the paid-mode seam
    that feeds :meth:`Gateway.stream`; mock mode keeps using :func:`compose_answer`.
    """
    lines: list[str] = []
    if facts:
        lines.append(f"Known facts: {facts}")

    lines.append(f"Intent: {intent}")
    lines.append("Context blocks:")
    if assembly.blocks:
        for block in assembly.blocks:
            tag = "primary" if block.data_layer == "primary" else "secondary"
            text = re.sub(r"\s+", " ", block.text).strip()
            lines.append(f"[chunk:{block.chunk_id}] (data_layer={tag}) {block.label}: {text}")
    else:
        lines.append("(no context blocks matched)")

    if assembly.gaps:
        lines.append("Known gaps:")
        for gap in assembly.gaps:
            lines.append(f"- {gap}")

    lines.append(f"Question: {question}")
    return "\n".join(lines)


def citation_event(block: ContextBlock) -> dict[str, str]:
    """Build the SSE citation payload for a cited block."""
    return {
        "type": "citation",
        "chunk_id": block.chunk_id,
        "item_id": block.item_id,
        "label": block.label,
        "data_layer": block.data_layer,
        "snippet": _snippet(block.text),
    }


def validate_answer(text: str, context_chunk_ids: set[str]) -> dict[str, int]:
    """Post-generation validation (LLD §2.5): count invalid and uncited claims.

    ``invalid_citations`` = cited chunk ids not present in the supplied context.
    ``uncited_claims`` = factual bullet lines that carry no ``[chunk:]`` marker.
    Both must be 0 for the Phase 2 Exit Gate.
    """
    cited_ids = set(_CITATION_RE.findall(text))
    invalid = sum(1 for cid in cited_ids if cid not in context_chunk_ids)
    uncited = sum(
        1 for line in text.splitlines() if line.strip().startswith("- ") and "[chunk:" not in line
    )
    return {"uncited_claims": uncited, "invalid_citations": invalid}
