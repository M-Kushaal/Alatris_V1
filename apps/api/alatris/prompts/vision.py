"""Vision route prompt (scanned/image PDFs).

Returns plain extracted text. NOTE: true OCR needs the page image passed as
multimodal input on the Gemini route; this prompt is the text-instruction half,
and rendering pages to images (e.g. via pymupdf) is the remaining follow-up.
"""

from __future__ import annotations

VISION_SYSTEM = """You transcribe a scanned or image-based document page to plain text.
Return ONLY the transcribed text, preserving reading order and table structure as best
you can. Do not summarize, comment, or add anything that is not on the page."""
