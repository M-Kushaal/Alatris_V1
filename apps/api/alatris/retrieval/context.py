"""Context assembly: turn reranked chunks into citeable, data-layer-tagged blocks.

Carries the primary/secondary distinction and any known gaps through to answer
generation so the answer rules can be enforced (Master §4.2 step 4, §6 LLD).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from alatris.retrieval.retrieve import RetrievedChunk


@dataclass(frozen=True)
class ContextBlock:
    """One citeable unit of context handed to answer generation."""

    chunk_id: str
    item_id: str
    label: str
    text: str
    data_layer: str
    item_type: str
    sub_type: str | None
    item_ts: datetime | None


@dataclass
class ContextAssembly:
    """The assembled context plus signals the answer rules depend on."""

    blocks: list[ContextBlock]
    has_primary: bool
    has_secondary: bool
    gaps: list[str] = field(default_factory=list)


def _label(file_name: str | None, section_path: str | None) -> str:
    name = file_name or "Untitled"
    return f"{name} — {section_path}" if section_path else name


def assemble_context(
    chunks: list[RetrievedChunk],
    *,
    failed_items: int = 0,
    extra_gaps: list[str] | None = None,
    token_budget: int = 12000,
) -> ContextAssembly:
    """Build context blocks, trim to the token budget, and derive gaps.

    Blocks arrive in reranked order; we keep them from the top until the budget
    is hit and never truncate mid-block (Phase 2 §2.4).
    """
    blocks: list[ContextBlock] = []
    used = 0
    for chunk in chunks:
        cost = len(chunk.text.split())
        if blocks and used + cost > token_budget:
            continue
        used += cost
        blocks.append(
            ContextBlock(
                chunk_id=chunk.chunk_id,
                item_id=chunk.item_id,
                label=_label(chunk.file_name, chunk.section_path),
                text=chunk.text,
                data_layer=chunk.data_layer,
                item_type=chunk.item_type,
                sub_type=chunk.sub_type,
                item_ts=chunk.item_ts,
            )
        )

    has_primary = any(block.data_layer == "primary" for block in blocks)
    has_secondary = any(block.data_layer == "secondary" for block in blocks)

    gaps: list[str] = []
    if blocks and not has_primary and has_secondary:
        gaps.append(
            "Only secondary sources (e.g. research) matched this question; "
            "no primary deal-team source was found."
        )
    if failed_items:
        gaps.append(f"{failed_items} document(s) failed processing and are not searchable.")
    if extra_gaps:
        gaps.extend(extra_gaps)
    return ContextAssembly(
        blocks=blocks, has_primary=has_primary, has_secondary=has_secondary, gaps=gaps
    )
