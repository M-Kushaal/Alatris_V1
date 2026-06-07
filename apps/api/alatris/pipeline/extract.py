"""Text extraction: structured parse first, vision-model fallback.

Phase 1 reads directly-decodable text files itself. Binary formats (PDF, scans,
office docs) fall back to the gateway ``vision`` route, which in mock mode returns
deterministic placeholder text — the real Docling parser and vision model plug in
behind this same function later (Master §6.2).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from alatris.core.gateway import Gateway, get_gateway
from alatris.pipeline.detect import Detection

ExtractionMethod = Literal["parser", "vision", "failed"]


@dataclass(frozen=True)
class Extraction:
    """Outcome of the extract step."""

    text: str
    method: ExtractionMethod


def extract_text(
    data: bytes,
    detection: Detection,
    *,
    gateway: Gateway | None = None,
) -> Extraction:
    """Extract text from ``data`` given its :class:`Detection`.

    Directly-decodable text is read in-process (``parser``). Otherwise the gateway
    ``vision`` route is used (``vision``). If both fail, returns ``failed`` with
    empty text so the caller can mark the item ``status='failed'``.
    """
    if detection.is_text:
        try:
            return Extraction(text=data.decode("utf-8").strip(), method="parser")
        except UnicodeDecodeError:
            pass  # Fall through to vision.

    gw = gateway or get_gateway()
    try:
        result = gw.complete("vision", [{"role": "user", "content": "extract"}])
        text = str(result.get("text", "")).strip()
        if text:
            return Extraction(text=text, method="vision")
    except Exception:
        pass

    return Extraction(text="", method="failed")
