"""Classification: item type, sub-type, and data layer.

Phase 1 uses a deterministic keyword/extension classifier so uploaded files land
in the correct database-view tabs without a model in the loop. The gateway
``classify`` route stays defined for a real model in a later phase; this function
is where that swap happens.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from alatris.core.gateway import Route, get_gateway
from alatris.pipeline.detect import Detection
from alatris.prompts.classify import CLASSIFY_SYSTEM

# Allowed values mirror the CHECK constraints on items.sub_type / data_layer.
SubType = str | None

# Sub-type detection by keyword. Order matters: earlier entries win on a tie.
_SUBTYPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("term_sheet", ("term sheet", "purchase price", "earnout", "exclusivity period")),
    ("cim", ("confidential information memorandum", "information memorandum", " cim ")),
    ("nda", ("non-disclosure", "nondisclosure", "confidentiality agreement", " nda ")),
    ("loi", ("letter of intent", " loi ")),
    ("ioi", ("indication of interest", " ioi ")),
    ("teaser", ("teaser", "company profile")),
    ("model", ("financial model", "valuation model")),
    ("research", ("research note", "analyst report", "equity research")),
)

# Extension hints for sub-type when text is inconclusive.
_SUBTYPE_BY_EXT: dict[str, str] = {
    "xls": "model",
    "xlsx": "model",
}

_SECONDARY_SUBTYPES = {"research"}


_UNCERTAIN_THRESHOLD = 0.7


@dataclass(frozen=True)
class Classification:
    """Outcome of the classify step."""

    item_type: str
    sub_type: SubType
    data_layer: str  # primary | secondary
    confidence: float
    uncertain: bool


def _match_subtype(haystack: str) -> SubType:
    for sub_type, needles in _SUBTYPE_KEYWORDS:
        if any(needle in haystack for needle in needles):
            return sub_type
    return None


def _classify_document_mock(text: str, filename: str, detection: Detection) -> Classification:
    """Deterministic document classifier (the mock implementation).

    A keyword sub-type hit is high; an extension-only hint or no hit is low and
    sets ``uncertain`` so the UI prompts for confirmation.
    """
    # Pad with spaces so single-token needles like " nda " match at boundaries.
    haystack = f" {filename.lower()} {text.lower()} "
    sub_type = _match_subtype(haystack)
    if sub_type is not None:
        confidence = 0.85
    else:
        sub_type = _SUBTYPE_BY_EXT.get(detection.extension)
        confidence = 0.6 if sub_type is not None else 0.5

    data_layer = "secondary" if sub_type in _SECONDARY_SUBTYPES else "primary"
    return Classification(
        item_type=detection.item_type,
        sub_type=sub_type,
        data_layer=data_layer,
        confidence=confidence,
        uncertain=confidence < _UNCERTAIN_THRESHOLD,
    )


def _classify_document_paid(text: str, filename: str, detection: Detection) -> Classification:
    """Document classifier backed by the gateway ``classify`` route.

    Maps the model's ``{item_type, sub_type, data_layer, confidence}`` onto the
    same :class:`Classification` shape, falling back to the deterministic
    heuristic for any missing/invalid key.
    """
    fallback = _classify_document_mock(text, filename, detection)
    prompt = f"FILENAME: {filename}\n\nTEXT:\n{text[:4000]}"
    data = get_gateway().complete_json(Route.CLASSIFY, CLASSIFY_SYSTEM, prompt)
    if not isinstance(data, dict):
        return fallback

    # item_type: trust detection (magic bytes) for the coarse type; the model
    # only refines it among documents, so keep the detected type as the source
    # of truth and fall back to it on any unexpected value.
    raw_item_type = data.get("item_type")
    item_type = raw_item_type if raw_item_type in {"email", "document", "transcript"} else None
    item_type = item_type or detection.item_type

    sub_type: SubType
    raw_sub_type = data.get("sub_type")
    valid_sub_types = {s for s, _ in _SUBTYPE_KEYWORDS}
    if raw_sub_type is None:
        sub_type = None
    elif raw_sub_type in valid_sub_types:
        sub_type = raw_sub_type
    else:
        sub_type = fallback.sub_type

    raw_layer = data.get("data_layer")
    if raw_layer in {"primary", "secondary"}:
        data_layer = raw_layer
    else:
        data_layer = "secondary" if sub_type in _SECONDARY_SUBTYPES else "primary"
    # Preserve the invariant the mock path enforces and downstream tabs assume:
    # research-class sub-types are always secondary regardless of the model.
    if sub_type in _SECONDARY_SUBTYPES:
        data_layer = "secondary"

    confidence = _coerce_confidence(data.get("confidence"), fallback.confidence)

    return Classification(
        item_type=item_type,
        sub_type=sub_type,
        data_layer=data_layer,
        confidence=confidence,
        uncertain=confidence < _UNCERTAIN_THRESHOLD,
    )


def _coerce_confidence(raw: Any, fallback: float) -> float:
    """Coerce a model confidence to a float in ``[0, 1]``; fall back if invalid."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return fallback
    value = float(raw)
    if value < 0.0 or value > 1.0:
        return fallback
    return value


def classify_item(text: str, filename: str, detection: Detection) -> Classification:
    """Classify an item from its extracted text, filename, and detection.

    Email/transcript are decided by magic bytes (confidence 1.0) in every mode.
    For documents, mock mode uses the deterministic keyword/extension heuristic
    while paid/free mode calls the gateway ``classify`` route and maps the result
    onto the same :class:`Classification` shape.
    """
    item_type = detection.item_type

    # Email/transcript are deterministic from detection — fully confident.
    if item_type in {"email", "transcript"}:
        return Classification(
            item_type=item_type,
            sub_type=None,
            data_layer="primary",
            confidence=1.0,
            uncertain=False,
        )

    if get_gateway().mode == "mock":
        return _classify_document_mock(text, filename, detection)
    return _classify_document_paid(text, filename, detection)
