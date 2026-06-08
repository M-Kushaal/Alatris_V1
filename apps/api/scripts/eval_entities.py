"""Entity extraction/resolution eval (Phase 3 Exit Gate).

Runs reference extraction over a labelled set and reports reference-level
precision and recall against the labels. Precision outranks recall (false links
destroy trust), so the gate is precision >= 0.90 and recall >= 0.75.

Extraction currently runs deterministically (the gateway ``extract`` route is the
seam for a real model); run with ``GATEWAY_MODE=paid`` once wired to measure the
real model. The labelled set here is a starter — expand to >=20 items with
hand-labelled references for the formal Exit-Gate run.

Usage (from apps/api):
    uv run python scripts/eval_entities.py
"""

from __future__ import annotations

import sys

from alatris.intelligence.extract_refs import extract_references
from alatris.intelligence.resolve import score_match
from alatris.models.alias import EntityAlias
from alatris.models.entity import Entity

PRECISION_FLOOR = 0.90
RECALL_FLOOR = 0.75
RESOLUTION_FLOOR = 0.85

# Each case: (label, item_type, text, email_meta, expected inferred-name set).
CASES: list[tuple[str, str, str, dict[str, str] | None, set[str]]] = [
    (
        "intro_email",
        "email",
        "Good to connect after the call.",
        {"from": "Rajesh Kumar <rajesh.kumar@apexcap.com>", "to": "banker@advisory.com", "cc": ""},
        {"Rajesh Kumar", "Apexcap", "banker", "Advisory"},
    ),
    (
        "dinner_transcript",
        "transcript",
        "Banker: We had dinner with Rajesh, a PE investor focused on Nordic software.\n"
        "CFO: He seemed interested.\n"
        "Banker: Let's follow up.",
        None,
        {"Rajesh"},
    ),
    (
        "term_sheet_doc",
        "document",
        "Buyer Apex Capital offers a purchase price of $120m. "
        "The deal is led by Meridian Partners as co-investor.",
        None,
        {"Apex Capital", "Meridian Partners"},
    ),
    (
        "cim_doc",
        "document",
        "Falcon Industries is advised by Crestline Advisors on this process.",
        None,
        {"Falcon Industries", "Crestline Advisors"},
    ),
    (
        "ioi_email",
        "email",
        "We are pleased to submit our indication of interest.",
        {"from": "Helena Schmidt <helena@northgate.com>", "to": "deals@advisory.com", "cc": ""},
        {"Helena Schmidt", "Northgate", "deals", "Advisory"},
    ),
    (
        "freemail_email",
        "email",
        "Quick note before the call.",
        {"from": "Tom Reed <tom.reed@gmail.com>", "to": "banker@advisory.com", "cc": ""},
        {"Tom Reed", "banker", "Advisory"},  # gmail.com is free-mail → no company
    ),
    (
        "board_transcript",
        "transcript",
        "Chair: Let's begin.\n"
        "Director: We met Priya, a managing director at Crestline Equity.\n"
        "Chair: Noted.",
        None,
        {"Priya", "Crestline Equity"},
    ),
    (
        "loi_doc",
        "document",
        "This letter of intent is between Apex Capital and Meridian Partners.",
        None,
        {"Apex Capital", "Meridian Partners"},
    ),
]

# Resolution cases: a reference's (name/email/domain) against candidate entities;
# the highest-scoring candidate must be the expected one (or None when the best
# score is below the review threshold). The deterministic scorer is the seam for
# a real model.
_RAJESH = Entity(entity_type="person", name="Rajesh Kumar", status="confirmed")
_RAJESH_ALIASES = [
    EntityAlias(
        entity_id=_RAJESH.id, alias_text="rajesh.kumar@apexcap.com", alias_type="email_address"
    ),
    EntityAlias(entity_id=_RAJESH.id, alias_text="Rajesh Kumar", alias_type="formal_name"),
]
_HELENA = Entity(entity_type="person", name="Helena Schmidt", status="confirmed")
_HELENA_ALIASES = [
    EntityAlias(entity_id=_HELENA.id, alias_text="Helena Schmidt", alias_type="formal_name")
]

RESOLUTION_CASES: list[tuple[str, str, str | None, str | None]] = [
    # (label, ref name, ref email, expected entity name or None)
    ("email_exact", "whoever", "rajesh.kumar@apexcap.com", "Rajesh Kumar"),
    ("first_name", "Rajesh", None, "Rajesh Kumar"),
    ("full_name", "Helena Schmidt", None, "Helena Schmidt"),
    ("stranger", "Quentin Vale", None, None),
]
_CANDIDATES = [(_RAJESH, _RAJESH_ALIASES), (_HELENA, _HELENA_ALIASES)]


def _normalise(name: str) -> str:
    return name.lower().strip()


def main() -> int:
    tp = fp = fn = 0
    print(f"{'case':22s} {'precision':>9s} {'recall':>7s}  missing / spurious")
    print("-" * 78)
    for label, item_type, text, email_meta, expected in CASES:
        refs = extract_references(item_type=item_type, text=text, email_meta=email_meta)
        predicted = {_normalise(r.inferred_name) for r in refs}
        want = {_normalise(n) for n in expected}

        case_tp = len(predicted & want)
        case_fp = len(predicted - want)
        case_fn = len(want - predicted)
        tp, fp, fn = tp + case_tp, fp + case_fp, fn + case_fn

        p = case_tp / (case_tp + case_fp) if (case_tp + case_fp) else 1.0
        r = case_tp / (case_tp + case_fn) if (case_tp + case_fn) else 1.0
        missing = sorted(want - predicted)
        spurious = sorted(predicted - want)
        print(f"{label:22s} {p:>9.0%} {r:>7.0%}  {missing} / {spurious}")

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    print("-" * 78)
    print(
        f"overall precision={precision:.0%} (floor {PRECISION_FLOOR:.0%}), "
        f"recall={recall:.0%} (floor {RECALL_FLOOR:.0%})"
    )

    # Resolution accuracy on the resolvable subset.
    print()
    print(f"{'resolution case':22s} expected -> predicted  ok")
    print("-" * 78)
    resolved_ok = 0
    from alatris.intelligence.resolve import REVIEW_THRESHOLD

    for label, name, email, expected in RESOLUTION_CASES:
        best_name: str | None = None
        best_conf = 0.0
        for entity, aliases in _CANDIDATES:
            conf, _ = score_match(
                name=name, email=email, domain=None, entity=entity, aliases=aliases
            )
            if conf > best_conf:
                best_conf, best_name = conf, entity.name
        predicted = best_name if best_conf >= REVIEW_THRESHOLD else None
        ok = predicted == expected
        resolved_ok += int(ok)
        print(f"{label:22s} {str(expected):20s} -> {str(predicted):16s} {'Y' if ok else 'N'}")
    resolution_acc = resolved_ok / len(RESOLUTION_CASES) if RESOLUTION_CASES else 0.0
    print("-" * 78)
    print(f"resolution accuracy={resolution_acc:.0%} (floor {RESOLUTION_FLOOR:.0%})")

    ok = (
        precision >= PRECISION_FLOOR
        and recall >= RECALL_FLOOR
        and resolution_acc >= RESOLUTION_FLOOR
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
