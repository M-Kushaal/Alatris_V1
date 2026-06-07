"""Classification accuracy report on the golden set (Phase 1 Exit Gate).

Runs detect → extract → classify over the golden corpus and compares the
predicted (item_type, sub_type) against the stored expectations, printing a
per-file table and an overall accuracy. Exits non-zero when accuracy < 90%.

The classifier currently runs deterministically (the gateway ``classify`` route
is the seam for a real Tier-F model). Run with ``GATEWAY_MODE=paid`` once that
route is wired to measure the real model — the script is unchanged.

Usage (from apps/api):
    uv run python scripts/eval_classification.py
"""

from __future__ import annotations

import sys

from alatris.core.config import get_settings
from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.extract import extract_text
from alatris.sampledata.corpus import golden_corpus

THRESHOLD = 0.90


def main() -> int:
    settings = get_settings()
    corpus = [s for s in golden_corpus() if s.expect.supported and s.expect.method != "failed"]

    rows: list[tuple[str, str, str, bool]] = []
    correct = 0
    for sample in corpus:
        detection = detect(sample.name, sample.content_type, sample.data)
        extraction = extract_text(sample.data, detection)
        result = classify_item(extraction.text, sample.name, detection)
        predicted = f"{result.item_type}/{result.sub_type or '-'}"
        expected = f"{sample.expect.item_type}/{sample.expect.sub_type or '-'}"
        ok = predicted == expected
        correct += int(ok)
        rows.append((sample.name, expected, predicted, ok))

    accuracy = correct / len(corpus) if corpus else 0.0

    print(f"Classification eval - GATEWAY_MODE={settings.gateway_mode}")
    print(f"{'file':28s} {'expected':22s} {'predicted':22s} ok")
    print("-" * 78)
    for name, expected, predicted, ok in rows:
        print(f"{name:28s} {expected:22s} {predicted:22s} {'Y' if ok else 'N'}")
    print("-" * 78)
    print(f"accuracy: {correct}/{len(corpus)} = {accuracy:.0%}  (threshold {THRESHOLD:.0%})")

    return 0 if accuracy >= THRESHOLD else 1


if __name__ == "__main__":
    sys.exit(main())
