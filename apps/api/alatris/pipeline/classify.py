"""Classification: item type, sub-type, and data layer.

Phase 1 uses a deterministic keyword/extension classifier so uploaded files land
in the correct database-view tabs without a model in the loop. The gateway
``classify`` route stays defined for a real model in a later phase; this function
is where that swap happens.
"""

from __future__ import annotations

from dataclasses import dataclass

from alatris.pipeline.detect import Detection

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


def classify_item(text: str, filename: str, detection: Detection) -> Classification:
    """Classify an item from its extracted text, filename, and detection.

    Confidence is deterministic in Phase 1: email/transcript are decided by magic
    bytes (1.0); a keyword sub-type hit is high; an extension-only hint or no hit
    is low and sets ``uncertain`` so the UI prompts for confirmation. A real model
    on the gateway ``classify`` route replaces this later.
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
        item_type=item_type,
        sub_type=sub_type,
        data_layer=data_layer,
        confidence=confidence,
        uncertain=confidence < _UNCERTAIN_THRESHOLD,
    )
