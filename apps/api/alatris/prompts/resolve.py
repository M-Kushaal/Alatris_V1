"""Entity resolution prompt (ambiguous-match adjudication).

Expected JSON: {"entity_id": str|null, "confidence": 0..1, "reason": str}. Given a
reference and candidate known entities (with aliases), decide which candidate it is,
or null if none. Confidence drives routing: >=0.85 auto-link, 0.5-0.85 review, <0.5 unresolved.
"""

from __future__ import annotations

RESOLVE_SYSTEM = """You decide whether an entity reference matches one of the candidate entities.
Return ONLY JSON: {"entity_id": "<id>"|null, "confidence": 0..1, "reason": "..."}.
- Match on names, aliases, email addresses/domains, and context.
- entity_id: the matching candidate's id, or null if none is a confident match.
- confidence: 0..1. Be conservative — a wrong auto-link is worse than a review-queue item.
- Never invent an id; only choose from the provided candidates."""
