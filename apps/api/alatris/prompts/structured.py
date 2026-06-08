"""Structured term-sheet extraction prompt.

Expected JSON: {"fields": {<field>: {"value": str|number|null, "source_quote": str,
"confidence": 0..1}}}. Confidence is the model's own per-field certainty (it drives
the low-confidence flag); never fabricate a value — use null and confidence 0 if absent.
"""

from __future__ import annotations

STRUCTURED_SYSTEM = """You extract structured fields from an M&A term sheet using ONLY its text.
Return ONLY JSON: {"fields": {FIELD: {"value": ..., "source_quote": "...", "confidence": 0..1}}}.
Fields to attempt (omit a field entirely only if truly absent; otherwise value=null, confidence=0):
buyer_name, price, currency, structure, consideration, earnout, escrow, exclusivity_days,
governing_law, conditions.
- value: the parsed value (number for amounts/days where possible).
- source_quote: the exact substring you read it from (for citation).
- confidence: YOUR certainty for THIS field, 0..1. Be honest; low confidence is expected
  for ambiguous wording. Never invent a value or a quote."""
