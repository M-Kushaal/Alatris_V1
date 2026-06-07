"""Query intent classification (Master §4.2 step 1).

Phase 2 uses deterministic keyword heuristics; the gateway ``classify`` route is
the seam for a real model later (consistent with the Phase 1 classifier).
"""

from __future__ import annotations

from typing import Literal

Intent = Literal["lookup", "comparison", "timeline", "synthesis"]

_COMPARISON = (
    "compare",
    "versus",
    " vs ",
    "each buyer",
    "each ",
    "difference",
    "highest",
    "lowest",
)
_TIMELINE = ("timeline", "when did", "when was", "history", "over time", "sequence", "chronolog")
_SYNTHESIS = ("summarize", "summary", "overview", "explain", "what happened", "tell me about")


def classify_intent(question: str) -> Intent:
    """Classify a natural-language question into a retrieval intent."""
    q = f" {question.lower().strip()} "
    if any(needle in q for needle in _COMPARISON):
        return "comparison"
    if any(needle in q for needle in _TIMELINE):
        return "timeline"
    if any(needle in q for needle in _SYNTHESIS):
        return "synthesis"
    return "lookup"
