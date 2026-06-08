"""Rerank route prompt (LLM-as-reranker on the cheap tier).

Expected JSON: {"scores": [{"i": <int index>, "s": <number 0..10>}]}.
"""

from __future__ import annotations

RERANK_SYSTEM = (
    "Score each passage 0-10 for how well it helps answer the question. "
    'Return ONLY JSON: {"scores":[{"i":int,"s":number}]}. '
    "Include every passage index exactly once. No prose, no code fence."
)
