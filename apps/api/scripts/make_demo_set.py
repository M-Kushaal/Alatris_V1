"""Generate a batch of mixed synthetic deal files for the Phase 1 manual E2E.

Drop the output folder into the upload zone in one batch and record: time to
all-ready, per-tab counts, and misclassification count (Phase 1 §4 Manual E2E).

Usage (from apps/api):
    uv run python scripts/make_demo_set.py --count 30 --out ./demo_set
"""

from __future__ import annotations

import argparse

from alatris.sampledata.corpus import demo_set, write_corpus


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a synthetic deal-file batch.")
    parser.add_argument("--count", type=int, default=30, help="number of files to generate")
    parser.add_argument("--out", default="./demo_set", help="output directory")
    args = parser.parse_args()

    files = demo_set(args.count)
    paths = write_corpus(files, args.out)

    counts: dict[str, int] = {}
    for sample in files:
        key = sample.expect.sub_type or sample.expect.item_type
        counts[key] = counts.get(key, 0) + 1

    print(f"Wrote {len(paths)} files to {args.out}")
    for key in sorted(counts):
        print(f"  {key:12s} {counts[key]}")


if __name__ == "__main__":
    main()
