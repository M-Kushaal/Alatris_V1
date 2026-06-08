"""Deterministic structured extraction for term sheets (LLD §7.3).

Phase work uses regex/keyword parsing so the dashboard shows REAL fields parsed
from the uploaded document (no model, no hardcoding) — every value returned is
read out of ``text``. The gateway ``structured`` route (a quality-tier model) is
the seam that replaces this later; the output shape stays the same.

Returns a flat ``{field: value}`` dict containing only the fields actually found,
so the UI can render a consistent matrix and show "—" for anything missing.
"""

from __future__ import annotations

import re
from typing import Any

from alatris.core.gateway import Route, get_gateway
from alatris.prompts.structured import STRUCTURED_SYSTEM

# Canonical field order the UI relies on for the comparison matrix.
TERM_SHEET_FIELDS: tuple[tuple[str, str], ...] = (
    ("buyer_name", "Buyer"),
    ("price", "Price"),
    ("currency", "Currency"),
    ("structure", "Structure"),
    ("consideration", "Consideration"),
    ("earnout", "Earnout"),
    ("escrow", "Escrow"),
    ("exclusivity_days", "Exclusivity"),
    ("governing_law", "Governing law"),
    ("conditions", "Conditions"),
)

_NUMBER_WORDS = {
    "thirty": 30,
    "forty": 40,
    "forty-five": 45,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "ninety": 90,
    "one hundred": 100,
}

_MONEY_RE = re.compile(
    r"(?:US)?(?:\$|£|€|usd|gbp|eur)\s?\d[\d,]*(?:\.\d+)?\s?(?:bn|billion|mm|m|million|k|thousand)?",
    re.IGNORECASE,
)


def _first(pattern: str, text: str, group: int = 1) -> str | None:
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group(group).strip() if match else None


def _buyer(text: str) -> str | None:
    # "Buyer Apex Capital offers ...", "Purchaser: Apex Capital", "Apex Capital offers"
    patterns = [
        r"(?:buyer|purchaser|acquirer)\s*(?:is|:)?\s*"
        r"([A-Z][A-Za-z0-9 .&'\-]{2,40}?)(?:\s+(?:offers|proposes|will|shall)|[.,\n])",
        r"([A-Z][A-Za-z0-9 .&'\-]{2,40}?)\s+offers\s+(?:a\s+)?(?:purchase\s+)?price",
    ]
    for pattern in patterns:
        value = _first(pattern, text)
        if value:
            return re.sub(r"\s+", " ", value).strip(" .,-")
    return None


def _price(text: str) -> str | None:
    # Prefer a money amount near the word "price"; else the first money amount.
    near = re.search(r"price[^.\n]*?(" + _MONEY_RE.pattern + r")", text, re.IGNORECASE)
    if near:
        return re.sub(r"\s+", " ", near.group(1)).strip()
    match = _MONEY_RE.search(text)
    return re.sub(r"\s+", " ", match.group(0)).strip() if match else None


def _currency(text: str) -> str | None:
    if "$" in text or re.search(r"\busd\b", text, re.IGNORECASE):
        return "USD"
    if "£" in text or re.search(r"\bgbp\b", text, re.IGNORECASE):
        return "GBP"
    if "€" in text or re.search(r"\beur\b", text, re.IGNORECASE):
        return "EUR"
    return None


def _structure(text: str) -> str | None:
    if re.search(r"asset\s+(?:purchase|deal|sale)", text, re.IGNORECASE):
        return "Asset"
    if re.search(r"(?:share|stock)\s+(?:purchase|deal|sale)", text, re.IGNORECASE):
        return "Share"
    return None


def _consideration(text: str) -> str | None:
    has_cash = re.search(r"\bcash\b", text, re.IGNORECASE) is not None
    has_stock = re.search(r"\b(?:stock|shares|equity)\b", text, re.IGNORECASE) is not None
    if has_cash and has_stock:
        return "Cash and stock"
    if has_cash:
        return "Cash"
    if has_stock:
        return "Stock"
    return None


def _earnout(text: str) -> str | None:
    return "Yes" if re.search(r"earn[- ]?out", text, re.IGNORECASE) else None


def _escrow(text: str) -> str | None:
    pct = _first(r"(\d{1,2}(?:\.\d+)?\s?%)\s*(?:escrow|holdback)", text)
    pct = pct or _first(r"escrow[^.\n]*?(\d{1,2}(?:\.\d+)?\s?%)", text)
    months = _first(r"escrow[^.\n]*?(\d{1,2})\s*months", text)
    parts = [p for p in (pct, f"{months} months" if months else None) if p]
    return ", ".join(parts) if parts else None


def _exclusivity_days(text: str) -> str | None:
    digit = _first(r"(\d{1,3})[- ]day(?:s)?\s+exclusiv", text) or _first(
        r"exclusiv[^.\n]*?(\d{1,3})\s*days", text
    )
    if digit:
        return f"{digit} days"
    for word, value in _NUMBER_WORDS.items():
        if re.search(word + r"\s+days?\s+(?:of\s+)?exclusiv", text, re.IGNORECASE) or re.search(
            r"exclusiv[^.\n]*?" + word + r"\s+days", text, re.IGNORECASE
        ):
            return f"{value} days"
    return None


def _governing_law(text: str) -> str | None:
    value = _first(
        r"govern(?:ed|ing)\s+(?:by\s+the\s+laws\s+of|law[:\s]+)\s*([A-Z][A-Za-z ]{2,30})",
        text,
    )
    value = value or _first(
        r"laws\s+of\s+(?:the\s+)?([A-Z][A-Za-z ]{2,30})\s+(?:apply|govern)", text
    )
    value = value or _first(r"([A-Z][A-Za-z ]{2,30})\s+law\s+applies", text)
    return value.strip(" .,") if value else None


def _conditions(text: str) -> str | None:
    count = len(re.findall(r"subject to|conditional upon|condition precedent", text, re.IGNORECASE))
    return str(count) if count else None


_EXTRACTORS = {
    "buyer_name": _buyer,
    "price": _price,
    "currency": _currency,
    "structure": _structure,
    "consideration": _consideration,
    "earnout": _earnout,
    "escrow": _escrow,
    "exclusivity_days": _exclusivity_days,
    "governing_law": _governing_law,
    "conditions": _conditions,
}

# Per-field confidence for the deterministic parser. Fuzzy fields (buyer name,
# inferred structure/consideration, condition counting) are intentionally below
# the 0.8 flag threshold so the UI surfaces them as "verify against source".
_CONFIDENCE = {
    "buyer_name": 0.78,
    "price": 0.9,
    "currency": 0.95,
    "structure": 0.7,
    "consideration": 0.7,
    "earnout": 0.85,
    "escrow": 0.9,
    "exclusivity_days": 0.9,
    "governing_law": 0.85,
    "conditions": 0.6,
}
_FLAG_THRESHOLD = 0.8


def extract_term_sheet_fields(text: str) -> dict[str, str]:
    """Parse term-sheet fields from ``text`` as a flat {field: value} dict."""
    result: dict[str, str] = {}
    for field, extractor in _EXTRACTORS.items():
        value = extractor(text)
        if value:
            result[field] = value
    return result


def _source_quote(text: str, value: str) -> str | None:
    """Find the line the value came from, for 'verify against source'."""
    for line in text.splitlines():
        if value.lower() in line.lower():
            return line.strip()[:240]
    needle = value.split()[0].lower() if value else ""
    if needle:
        for line in text.splitlines():
            if needle in line.lower():
                return line.strip()[:240]
    return None


def _extract_term_sheet_mock(text: str) -> dict[str, dict[str, object]]:
    """Deterministic regex parser (the mock implementation).

    Each found field → ``{value, source_quote, confidence, flagged}`` where
    ``flagged`` is True when confidence < 0.8 (rendered, never silently dropped).
    """
    result: dict[str, dict[str, object]] = {}
    for field, extractor in _EXTRACTORS.items():
        value = extractor(text)
        if not value:
            continue
        confidence = _CONFIDENCE.get(field, 0.75)
        result[field] = {
            "value": value,
            "source_quote": _source_quote(text, value),
            "confidence": confidence,
            "flagged": confidence < _FLAG_THRESHOLD,
        }
    return result


def _coerce_confidence(raw: Any) -> float:
    """Coerce a model per-field confidence to a float in ``[0, 1]``.

    Defaults to ``0.0`` for missing/invalid values so the field is flagged for
    verification rather than silently trusted.
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 0.0
    value = float(raw)
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def _extract_term_sheet_paid(text: str) -> dict[str, dict[str, object]]:
    """Term-sheet extraction backed by the gateway ``structured`` route.

    Builds the same per-field ``{value, source_quote, confidence, flagged}``
    structure as the mock parser, but uses the model's real per-field confidence
    (and ``flagged = confidence < 0.8``) in place of the hardcoded table.
    """
    data = get_gateway().complete_json(Route.STRUCTURED, STRUCTURED_SYSTEM, text)
    fields = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(fields, dict):
        return {}

    result: dict[str, dict[str, object]] = {}
    for field, _label in TERM_SHEET_FIELDS:
        spec = fields.get(field)
        if not isinstance(spec, dict):
            continue
        raw_value = spec.get("value")
        if raw_value is None or raw_value == "":
            continue
        value = raw_value if isinstance(raw_value, str) else str(raw_value)
        source_quote = spec.get("source_quote")
        if not isinstance(source_quote, str):
            source_quote = None
        confidence = _coerce_confidence(spec.get("confidence"))
        result[field] = {
            "value": value,
            "source_quote": source_quote,
            "confidence": confidence,
            "flagged": confidence < _FLAG_THRESHOLD,
        }
    return result


def extract_term_sheet(text: str) -> dict[str, dict[str, object]]:
    """Parse term-sheet fields with provenance per the LLD schema.

    Each found field → ``{value, source_quote, confidence, flagged}`` where
    ``flagged`` is True when confidence < 0.8 (rendered, never silently dropped).
    Mock mode uses the deterministic regex parser; paid/free mode uses the
    gateway ``structured`` route with the model's real per-field confidence.
    """
    if get_gateway().mode == "mock":
        return _extract_term_sheet_mock(text)
    return _extract_term_sheet_paid(text)
