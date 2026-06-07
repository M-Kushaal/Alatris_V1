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

PRECISION_FLOOR = 0.90
RECALL_FLOOR = 0.75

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
]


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
    return 0 if precision >= PRECISION_FLOOR and recall >= RECALL_FLOOR else 1


if __name__ == "__main__":
    sys.exit(main())
