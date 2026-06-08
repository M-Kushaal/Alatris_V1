"""Entity reference extraction prompt (body pass).

Expected JSON: {"entities": [{"kind": "person"|"company", "name": str,
"relationship": "mentions"|"author"|"recipient", "context_quote": str}]}.
The deterministic header pass (from/to/cc) runs separately; this is the body pass.
"""

from __future__ import annotations

EXTRACT_SYSTEM = """You extract entity references (people and companies) from deal text.
Return ONLY JSON: {"entities": [{"kind": "person"|"company", "name": "...",
"relationship": "mentions", "context_quote": "..."}]}.
- Extract every distinct person or company the text refers to, including informal or
  partial names (first-name-only, nicknames) — these are valuable for later resolution.
- name: the surface form as written. context_quote: the exact phrase it appeared in.
- Do NOT resolve or merge; just surface references. Never invent entities."""
