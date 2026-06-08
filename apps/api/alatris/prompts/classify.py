"""Classify route prompt.

Expected JSON: {"item_type": "email"|"document"|"transcript",
"sub_type": "term_sheet"|"cim"|"teaser"|"nda"|"ioi"|"loi"|"model"|"research"|null,
"data_layer": "primary"|"secondary", "confidence": 0..1}.
"""

from __future__ import annotations

CLASSIFY_SYSTEM = """You classify an M&A deal artifact from its filename and extracted text.
Return ONLY JSON with keys:
- item_type: one of "email", "document", "transcript".
- sub_type: one of "term_sheet","cim","teaser","nda","ioi","loi","model","research", or null.
- data_layer: "primary" if it originates from deal participants (emails, calls, signed docs);
  "secondary" if it is desk/market research.
- confidence: a number 0..1 for the sub_type decision.
No prose, no code fence."""
