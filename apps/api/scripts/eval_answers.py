"""Answer eval harness against the live API (Phase 2 Exit Gate).

Seeds a fresh deal with the golden corpus, runs every question in
``tests/golden/questions.yaml`` through the streaming query endpoint, and checks:

  (a) cited item ids superset the expected sources,
  (b) invalid_citations == 0,
  (c) uncited_claims == 0,
  (d) the conflict question carries the primary value and an explicit conflict,
  (e) the unanswerable question returns no citations.

Prints a per-question pass table and latency percentiles (retrieval / first
token). Human spot-grades the actual numbers. CI stays on mock; this is run
locally with ``GATEWAY_MODE=paid`` and real keys for the Exit Gate.

Usage (from apps/api, with the API running):
    uv run python scripts/eval_answers.py --api http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any

import httpx
import yaml

from alatris.sampledata.corpus import golden_corpus

THRESHOLD = 0.90
QUESTIONS_PATH = os.path.join(os.path.dirname(__file__), "..", "tests", "golden", "questions.yaml")


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[index]


def _seed_deal(client: httpx.Client) -> tuple[str, dict[str, str]]:
    """Create a deal, upload the golden corpus, return (deal_id, name->item_id)."""
    deal = client.post(
        "/v1/deals", json={"codename": "Eval Falcon", "mandate_type": "sell_side"}
    ).json()
    deal_id = deal["id"]

    files = [
        ("files", (s.name, s.data, s.content_type)) for s in golden_corpus() if s.expect.supported
    ]
    client.post(f"/v1/deals/{deal_id}/items", files=files)

    # Poll until nothing is processing (worker mode); inline mode is already done.
    name_to_id: dict[str, str] = {}
    for _ in range(60):
        items = client.get(f"/v1/deals/{deal_id}/items?limit=200").json()["items"]
        name_to_id = {i["file_name"]: i["id"] for i in items if i.get("file_name")}
        if items and not any(i["status"] == "processing" for i in items):
            break
        time.sleep(1)
    return deal_id, name_to_id


def _ask(client: httpx.Client, deal_id: str, question: str) -> dict[str, Any]:
    """POST a question, consume the SSE stream, return collected events."""
    text_parts: list[str] = []
    citations: list[dict[str, Any]] = []
    done: dict[str, Any] = {}
    intent = ""
    with client.stream(
        "POST", f"/v1/deals/{deal_id}/query", json={"question": question}
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            etype = event.get("type")
            if etype == "intent":
                intent = event["intent"]
            elif etype == "token":
                text_parts.append(event["text"])
            elif etype == "citation":
                citations.append(event)
            elif etype == "done":
                done = event
    return {
        "text": "".join(text_parts),
        "citations": citations,
        "done": done,
        "intent": intent,
    }


def _check(q: dict[str, Any], result: dict[str, Any], name_to_id: dict[str, str]) -> list[str]:
    """Return a list of failure reasons (empty == pass)."""
    fails: list[str] = []
    done = result["done"]
    cited_item_ids = {c["item_id"] for c in result["citations"]}
    kind = q.get("kind", "normal")

    if done.get("invalid_citations", 1) != 0:
        fails.append("invalid_citations>0")

    if kind == "unanswerable":
        if cited_item_ids:
            fails.append("fabricated_citations")
        return fails

    if done.get("uncited_claims", 1) != 0:
        fails.append("uncited_claims>0")

    expected_ids = {name_to_id.get(n) for n in q.get("expected_sources", [])}
    expected_ids.discard(None)
    if not expected_ids <= cited_item_ids:
        fails.append("missing_expected_sources")

    if kind == "conflict":
        text = result["text"].lower()
        if q.get("primary_value", "").lower() not in text:
            fails.append("missing_primary_value")
        if not any(term in text for term in q.get("conflict_terms", [])):
            fails.append("conflict_not_flagged")

    return fails


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Phase 2 answer eval.")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="API base URL")
    args = parser.parse_args()

    with open(QUESTIONS_PATH, encoding="utf-8") as handle:
        questions: list[dict[str, Any]] = yaml.safe_load(handle)

    client = httpx.Client(base_url=args.api, timeout=60.0)
    mode = "?"
    try:
        mode = client.get("/healthz").json().get("gateway_mode", "?")
    except Exception:
        pass

    deal_id, name_to_id = _seed_deal(client)

    retrieval_ms: list[float] = []
    first_token_ms: list[float] = []
    rows: list[tuple[str, str, bool, str]] = []
    passed = 0

    for q in questions:
        result = _ask(client, deal_id, q["question"])
        fails = _check(q, result, name_to_id)
        ok = not fails
        passed += int(ok)
        done = result["done"]
        retrieval_ms.append(float(done.get("retrieval_ms", 0)))
        first_token_ms.append(float(done.get("first_token_ms", 0)))
        rows.append((q["id"], q.get("intent", "-"), ok, ", ".join(fails)))

    accuracy = passed / len(questions) if questions else 0.0

    print(f"Answer eval - API={args.api} gateway_mode={mode}")
    print(f"{'id':22s} {'intent':12s} ok  reasons")
    print("-" * 78)
    for qid, intent, ok, reasons in rows:
        print(f"{qid:22s} {intent:12s} {'Y' if ok else 'N'}   {reasons}")
    print("-" * 78)
    print(f"passed: {passed}/{len(questions)} = {accuracy:.0%}  (threshold {THRESHOLD:.0%})")
    print(
        f"retrieval ms  p50={_percentile(retrieval_ms, 50):.0f}  "
        f"p95={_percentile(retrieval_ms, 95):.0f}   (target p50<=800)"
    )
    print(
        f"first-token ms p50={_percentile(first_token_ms, 50):.0f}  "
        f"p95={_percentile(first_token_ms, 95):.0f}   (target p50<=1500, p95<=3000)"
    )

    return 0 if accuracy >= THRESHOLD else 1


if __name__ == "__main__":
    sys.exit(main())
