"""Consolidated eval runner — ONE report vs the Exit-Gate thresholds (Workstream I).

Runs the classification, entity-resolution, and answer evals and prints a single
PASS/FAIL summary. Run in paid mode to measure the real models:

    GATEWAY_MODE=paid OPENAI_API_KEY=... GOOGLE_API_KEY=... \
        uv run python scripts/run_evals.py

Classification and entity evals run in-process. The answer eval streams over HTTP,
so it needs a running API — point it with --api (default http://127.0.0.1:8000).
If the API is unreachable the answer eval is reported SKIP (it is NEVER silently
counted as passing). Overall exit is non-zero if any eval FAILs.
"""

from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
from dataclasses import dataclass

# Make the scripts/ package importable when run directly (python scripts/run_evals.py).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from scripts.eval_classification import main as classification_main  # noqa: E402
from scripts.eval_entities import main as entities_main  # noqa: E402


@dataclass
class EvalResult:
    name: str
    status: str  # PASS | FAIL | SKIP
    detail: str = ""


def _run_inproc(name: str, fn: object) -> EvalResult:
    try:
        code = fn()  # type: ignore[operator]
    except Exception as exc:  # noqa: BLE001 - report, don't crash the whole run
        return EvalResult(name, "FAIL", f"error: {exc}")
    return EvalResult(name, "PASS" if code == 0 else "FAIL")


def _run_answers(api: str) -> EvalResult:
    import httpx

    try:
        httpx.Client(base_url=api, timeout=5.0).get("/healthz")
    except Exception:  # noqa: BLE001
        return EvalResult("answers", "SKIP", f"API {api} unreachable — start it, then re-run")
    proc = subprocess.run(  # noqa: S603 - fixed argv, our own script
        [sys.executable, str(pathlib.Path(__file__).with_name("eval_answers.py")), "--api", api],
        check=False,
    )
    return EvalResult("answers", "PASS" if proc.returncode == 0 else "FAIL")


def summarize(results: list[EvalResult]) -> tuple[str, int]:
    """Render the consolidated report and the overall exit code (1 if any FAIL)."""
    lines = ["", "=== Eval summary (Exit-Gate thresholds) ==="]
    for result in results:
        lines.append(f"  {result.name:16s} {result.status:5s} {result.detail}")
    failed = [r for r in results if r.status == "FAIL"]
    skipped = [r for r in results if r.status == "SKIP"]
    lines.append("")
    if failed:
        lines.append(f"OVERALL: FAIL ({len(failed)} eval(s) failed)")
    else:
        suffix = f" ({len(skipped)} skipped)" if skipped else ""
        lines.append(f"OVERALL: PASS{suffix}")
    return "\n".join(lines), (1 if failed else 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run all evals; print one report.")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="answer-eval API base URL")
    parser.add_argument("--skip-answers", action="store_true", help="skip the answer eval")
    args = parser.parse_args()

    results = [
        _run_inproc("classification", classification_main),
        _run_inproc("entities", entities_main),
    ]
    if not args.skip_answers:
        results.append(_run_answers(args.api))

    report, code = summarize(results)
    print(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
