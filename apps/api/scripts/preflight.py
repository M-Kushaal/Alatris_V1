"""Preflight check for paid/free mode — run before the first real request.

Two stages:
  1. Structural validation (the same check the API/worker run at startup):
     known provider per route, non-empty model id, required keys present,
     EMBEDDING_DIM no longer the mock value.
  2. Live model-id cross-check: fetch the models each key can actually call and
     report exactly which route -> model id is NOT callable, before any request
     spends money.

Exit code 0 only when every route's model id is callable. Anything else exits 1.

Usage (from apps/api, with real keys + GATEWAY_MODE=paid in the env or .env):
    uv run python scripts/preflight.py
"""

from __future__ import annotations

from alatris.core.config import get_settings
from alatris.core.gateway_config import (
    GatewayConfigError,
    build_route_config,
    validate_gateway_config,
)


def _openai_models(api_key: str) -> list[str]:
    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    return sorted(m.id for m in client.models.list())


def _gemini_models(api_key: str) -> list[str]:
    from google import genai

    client = genai.Client(api_key=api_key)
    return sorted(m.name for m in client.models.list())


def _deepseek_models(api_key: str, base_url: str) -> list[str]:
    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url=base_url)
    return sorted(m.id for m in client.models.list())


def _norm(model_id: str) -> str:
    """Normalise a model id for comparison (drop a Gemini ``models/`` prefix)."""
    return model_id.split("/", 1)[1] if model_id.startswith("models/") else model_id


def main() -> int:
    settings = get_settings()

    if settings.gateway_mode == "mock":
        print("GATEWAY_MODE=mock — nothing to preflight (no real models are called).")
        return 0

    route_config = build_route_config()

    # Stage 1: structural validation.
    try:
        validate_gateway_config(settings, route_config)
    except GatewayConfigError as exc:
        print("Config error:\n")
        print(exc)
        return 1
    print("Structural config OK.")

    # Stage 2: live model-id cross-check. Fetch callable sets per provider lazily,
    # only for the providers the routes actually use.
    callable_by_provider: dict[str, set[str]] = {}
    fetch_errors: list[str] = []

    def callable_set(provider: str) -> set[str] | None:
        if provider in callable_by_provider:
            return callable_by_provider[provider]
        try:
            if provider == "openai":
                models = _openai_models(settings.openai_api_key or "")
            elif provider == "gemini":
                models = _gemini_models(settings.google_api_key or "")
            elif provider == "deepseek":
                models = _deepseek_models(
                    settings.deepseek_api_key or "", settings.deepseek_base_url
                )
            else:
                return None
        except Exception as exc:  # noqa: BLE001 - surface provider error per route
            fetch_errors.append(f"{provider}: {exc}")
            callable_by_provider[provider] = set()
            return None
        normalised = {_norm(m) for m in models}
        callable_by_provider[provider] = normalised
        return normalised

    problems: list[str] = []
    for route, cfg in route_config.items():
        provider = str(cfg.get("provider"))
        model = str(cfg.get("model"))
        available = callable_set(provider)
        if available is None:
            problems.append(
                f"route '{route}': could not verify model {model!r} "
                f"(provider '{provider}' model list unavailable)"
            )
            continue
        if _norm(model) not in available:
            problems.append(
                f"route '{route}': model {model!r} is NOT callable by your "
                f"'{provider}' key (set ROUTE_{route.name}_MODEL to a valid id)"
            )

    if fetch_errors:
        print("\nProvider list errors:")
        for err in fetch_errors:
            print(f"  - {err}")

    if problems:
        print("\nModel-id problems:")
        for prob in problems:
            print(f"  - {prob}")
        print("\nRun `scripts/list_models.py` to see the exact callable model ids.")
        return 1

    print("All route model ids are callable. Preflight passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
