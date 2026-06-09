"""Eval runner summary logic (Workstream I)."""

from __future__ import annotations

from scripts.run_evals import EvalResult, summarize


def test_summary_all_pass() -> None:
    report, code = summarize([EvalResult("classification", "PASS"), EvalResult("entities", "PASS")])
    assert code == 0
    assert "OVERALL: PASS" in report


def test_summary_any_fail_is_nonzero() -> None:
    report, code = summarize(
        [EvalResult("classification", "PASS"), EvalResult("answers", "FAIL", "uncited claim")]
    )
    assert code == 1
    assert "OVERALL: FAIL" in report
    assert "uncited claim" in report


def test_summary_skip_does_not_fail() -> None:
    report, code = summarize(
        [EvalResult("classification", "PASS"), EvalResult("answers", "SKIP", "API unreachable")]
    )
    assert code == 0
    assert "skipped" in report
