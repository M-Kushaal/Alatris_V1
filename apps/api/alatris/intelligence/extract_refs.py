"""Reference extraction (Phase 3 §2.1).

Two passes:

1. **Deterministic email-header pass** (zero model calls): from/to/cc → person
   references (display name + address) and company references (domain, unless a
   free-mail provider). Free-mail addresses yield only a person reference.
2. **Model pass** — here a deterministic stand-in that pulls proper-noun people
   and companies (plus appositive "Name, a <role>" introductions) out of the
   body. The gateway ``extract`` route is the seam for a real model; the output
   shape (``Reference``) is unchanged.

Every reference carries a stable ``ref_index`` within the item so the backward
scan can address it without re-reading the document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from email.utils import getaddresses
from typing import Any

from alatris.core.gateway import Route, get_gateway
from alatris.prompts.extract import EXTRACT_SYSTEM

# Free-mail domains yield a person reference but never a company reference.
FREE_MAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "outlook.com",
        "hotmail.com",
        "yahoo.com",
        "icloud.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
    }
)

_COMPANY_SUFFIXES = (
    "Capital",
    "Group",
    "Partners",
    "Holdings",
    "Ventures",
    "Equity",
    "Fund",
    "Advisors",
    "Industries",
    "Technologies",
    "Inc",
    "LLC",
    "Ltd",
    "PLC",
    "GmbH",
)
_ROLE_WORDS = (
    "CEO",
    "CFO",
    "COO",
    "CTO",
    "chairman",
    "founder",
    "partner",
    "investor",
    "director",
    "analyst",
    "advisor",
    "counsel",
)

# A proper-noun phrase: 1-4 TitleCase tokens (allowing & and -).
_PROPER_NOUN = re.compile(r"\b([A-Z][A-Za-z&'\-]+(?:\s+[A-Z][A-Za-z&'\-]+){0,3})\b")
# "Rajesh, a PE investor" / "Helena, the Nordic fund partner". Case-SENSITIVE so
# the leading TitleCase requirement actually holds (it is the name, not "with").
_APPOSITIVE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?),\s+(?:a|an|the)\s+([^.,\n]{0,60})")


@dataclass
class Reference:
    """One extracted entity reference (LLD schema)."""

    ref_index: int
    raw_text: str
    inferred_name: str
    entity_type: str  # person | company
    relationship: str  # author | recipient | mentions
    attributes: dict[str, str] = field(default_factory=dict)
    quote_context: str = ""

    def embed_text(self) -> str:
        """The text embedded into the ``refs`` collection for backward scans."""
        parts = [self.raw_text, self.inferred_name, *self.attributes.values(), self.quote_context]
        return " ".join(p for p in parts if p)


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def _company_from_domain(domain: str) -> str:
    # apexcap.com -> Apexcap; first label, title-cased.
    label = domain.split(".")[0]
    return label[:1].upper() + label[1:] if label else domain


def _header_refs(email_meta: dict[str, str], start: int) -> list[Reference]:
    refs: list[Reference] = []
    index = start
    seen_companies: set[str] = set()
    for field_name, relationship in (("from", "author"), ("to", "recipient"), ("cc", "recipient")):
        raw = email_meta.get(field_name) or ""
        for display, address in getaddresses([raw]):
            address = address.strip().lower()
            if not address or "@" not in address:
                continue
            name = display.strip() or address.split("@")[0]
            domain = _domain(address)
            refs.append(
                Reference(
                    ref_index=index,
                    raw_text=display.strip() or address,
                    inferred_name=name,
                    entity_type="person",
                    relationship=relationship,
                    attributes={"email": address, **({"company": domain} if domain else {})},
                    quote_context=f"{field_name}: {raw}",
                )
            )
            index += 1
            if domain and domain not in FREE_MAIL_DOMAINS and domain not in seen_companies:
                seen_companies.add(domain)
                refs.append(
                    Reference(
                        ref_index=index,
                        raw_text=domain,
                        inferred_name=_company_from_domain(domain),
                        entity_type="company",
                        relationship="mentions",
                        attributes={"domain": domain},
                        quote_context=f"{field_name}: {raw}",
                    )
                )
                index += 1
    return refs


# Leading words that precede a name but aren't part of it ("Buyer Apex Capital").
_LEADING_NOISE = frozenset(
    {"Buyer", "Purchaser", "Acquirer", "Seller", "Mr", "Mrs", "Ms", "Dr", "The"}
)


def _clean_name(name: str) -> str:
    tokens = name.split()
    while len(tokens) > 1 and tokens[0] in _LEADING_NOISE:
        tokens = tokens[1:]
    return " ".join(tokens)


def _is_company(name: str) -> bool:
    padded = f" {name} "
    return any(name.endswith(suffix) or f" {suffix} " in padded for suffix in _COMPANY_SUFFIXES)


def _line_for(text: str, span_start: int) -> str:
    line_start = text.rfind("\n", 0, span_start) + 1
    line_end = text.find("\n", span_start)
    return text[line_start : line_end if line_end != -1 else len(text)].strip()[:240]


def _body_refs(text: str, start: int) -> list[Reference]:
    refs: list[Reference] = []
    index = start
    seen: set[str] = set()

    def add(name: str, entity_type: str, span: int, attributes: dict[str, str]) -> None:
        nonlocal index
        name = _clean_name(name)
        key = name.lower()
        if key in seen or len(name) < 2:
            return
        seen.add(key)
        refs.append(
            Reference(
                ref_index=index,
                raw_text=name,
                inferred_name=name,
                entity_type=entity_type,
                relationship="mentions",
                attributes=attributes,
                quote_context=_line_for(text, span),
            )
        )
        index += 1

    # Appositive introductions carry a role, so take them first (richer attrs).
    for match in _APPOSITIVE.finditer(text):
        name = match.group(1).strip()
        descriptor = match.group(2).strip()
        attributes: dict[str, str] = {"role": descriptor} if descriptor else {}
        add(name, "company" if _is_company(name) else "person", match.start(1), attributes)

    # Companies by suffix, then remaining multi-word proper nouns as people.
    for match in _PROPER_NOUN.finditer(text):
        name = match.group(1).strip()
        if _is_company(name):
            add(name, "company", match.start(1), {})
        elif " " in name:  # multi-token TitleCase → likely a person name
            add(name, "person", match.start(1), {})

    return refs


# Entity kinds the model may emit, mapped to our ``entity_type`` vocabulary.
_KIND_TO_TYPE = {"person": "person", "company": "company"}


def _model_body_refs(text: str, start: int) -> list[Reference]:
    """Paid body pass: pull body references from the EXTRACT model route.

    Produces the SAME ``Reference`` shape, dedup, and ``ref_index`` assignment as
    the deterministic ``_body_refs`` stand-in (relationship is always ``mentions``
    for the body pass; the header pass owns author/recipient).
    """
    refs: list[Reference] = []
    index = start
    seen: set[str] = set()

    data: Any = get_gateway().complete_json(Route.EXTRACT, EXTRACT_SYSTEM, text)
    entities = data.get("entities", []) if isinstance(data, dict) else []
    if not isinstance(entities, list):
        return refs

    for entity in entities:
        if not isinstance(entity, dict):
            continue
        name = _clean_name(str(entity.get("name") or "").strip())
        key = name.lower()
        if not name or key in seen or len(name) < 2:
            continue
        kind = str(entity.get("kind") or "").strip().lower()
        entity_type = _KIND_TO_TYPE.get(kind) or ("company" if _is_company(name) else "person")
        quote = str(entity.get("context_quote") or "").strip()[:240]
        seen.add(key)
        refs.append(
            Reference(
                ref_index=index,
                raw_text=name,
                inferred_name=name,
                entity_type=entity_type,
                relationship="mentions",
                attributes={},
                quote_context=quote,
            )
        )
        index += 1

    return refs


def extract_references(
    *,
    item_type: str,
    text: str,
    email_meta: dict[str, str] | None = None,
) -> list[Reference]:
    """Extract all entity references from an item (header pass + body pass)."""
    refs: list[Reference] = []
    if item_type == "email" and email_meta:
        # Header pass is deterministic in both modes (zero model calls).
        refs.extend(_header_refs(email_meta, start=0))
    if get_gateway().mode == "mock":
        refs.extend(_body_refs(text, start=len(refs)))
    else:
        refs.extend(_model_body_refs(text, start=len(refs)))
    # Re-index densely so ref_index is stable and contiguous.
    for position, ref in enumerate(refs):
        ref.ref_index = position
    return refs
