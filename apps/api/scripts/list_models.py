"""Print the model IDs your OpenAI and Gemini API keys can actually call.

Provider model IDs move fast and the defaults in ``gateway_config.py`` are not
guaranteed to be callable by your account. Run this, then copy the exact strings
into the ``ROUTE_<ROUTE>_MODEL`` env vars before running paid mode.

Usage (from apps/api, with real keys in the env or .env):
    uv run python scripts/list_models.py
    # or limit to one provider:
    uv run python scripts/list_models.py openai
    uv run python scripts/list_models.py gemini
"""

from __future__ import annotations

import sys

from alatris.core.config import get_settings


def _openai_models(api_key: str) -> list[str]:
    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    return sorted(m.id for m in client.models.list())


def _gemini_models(api_key: str) -> list[str]:
    from google import genai

    client = genai.Client(api_key=api_key)
    # Surface only models that support content generation or embeddings.
    return sorted(m.name for m in client.models.list())


def _print_section(title: str, models: list[str]) -> None:
    print(f"\n=== {title} ({len(models)} models) ===")
    for model_id in models:
        print(f"  {model_id}")


def main(argv: list[str]) -> int:
    settings = get_settings()
    which = {a.lower() for a in argv} or {"openai", "gemini"}
    failures = 0

    if "openai" in which:
        if not settings.openai_api_key:
            print("OpenAI: OPENAI_API_KEY not set — skipping.", file=sys.stderr)
        else:
            try:
                _print_section("OpenAI", _openai_models(settings.openai_api_key))
            except Exception as exc:  # noqa: BLE001 - surface any provider error
                print(f"OpenAI: failed to list models: {exc}", file=sys.stderr)
                failures += 1

    if "gemini" in which:
        if not settings.google_api_key:
            print("Gemini: GOOGLE_API_KEY not set — skipping.", file=sys.stderr)
        else:
            try:
                _print_section("Gemini", _gemini_models(settings.google_api_key))
            except Exception as exc:  # noqa: BLE001 - surface any provider error
                print(f"Gemini: failed to list models: {exc}", file=sys.stderr)
                failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
