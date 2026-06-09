"""Per-route model assignment — env-driven, with the table as defaults.

Each model-touching route maps to a provider + model + sampling config. Provider
is one of ``gemini`` | ``openai`` | ``deepseek`` (DeepSeek is OpenAI-compatible and
shares the client class via a different base_url).

:data:`ROUTE_DEFAULTS` is the built-in table. Every field is overridable per route
via environment variables, so pinning a model is an env change, never a code edit:

    ROUTE_<ROUTE>_PROVIDER     e.g. ROUTE_ANSWER_PROVIDER=openai
    ROUTE_<ROUTE>_MODEL        e.g. ROUTE_ANSWER_MODEL=gpt-4o-mini
    ROUTE_<ROUTE>_MAX_TOKENS   e.g. ROUTE_ANSWER_MAX_TOKENS=2048
    ROUTE_<ROUTE>_TEMPERATURE  e.g. ROUTE_ANSWER_TEMPERATURE=0.2

``<ROUTE>`` is the upper-cased route name (CLASSIFY, EXTRACT, RESOLVE, VISION,
STRUCTURED, ANSWER, EMBED, RERANK). The embedding vector size is governed by
``EMBEDDING_DIM`` (see :class:`alatris.core.config.Settings`), not here.

IMPORTANT: provider model IDs and prices move fast. The defaults below mirror the
integration spec but are NOT guaranteed to be callable by your keys. Verify the
exact, current IDs with ``scripts/list_models.py`` and pin them via the env vars
above before running paid mode; ``scripts/preflight.py`` cross-checks them live.
"""

from __future__ import annotations

import os
from enum import StrEnum
from typing import Any

__all__ = [
    "PROVIDERS",
    "ROUTE_CONFIG",
    "ROUTE_DEFAULTS",
    "GatewayConfigError",
    "Route",
    "build_route_config",
    "required_provider_keys",
    "validate_gateway_config",
]


class Route(StrEnum):
    """Named model routes. The string value is the stable wire/route id."""

    CLASSIFY = "classify"
    EXTRACT = "extract"
    RESOLVE = "resolve"
    VISION = "vision"
    STRUCTURED = "structured"
    ANSWER = "answer"
    EMBED = "embed"
    RERANK = "rerank"


#: The providers the gateway knows how to call.
PROVIDERS = frozenset({"openai", "gemini", "deepseek"})

#: Provider -> the Settings attribute holding its API key.
_PROVIDER_KEY_ATTR: dict[str, str] = {
    "openai": "openai_api_key",
    "gemini": "google_api_key",
    "deepseek": "deepseek_api_key",
}

#: The mock embedding dimension; refusing this in real modes is a guard against
#: serving the toy hashing-embedder size against a real vector store.
_MOCK_EMBEDDING_DIM = 8


class GatewayConfigError(RuntimeError):
    """Raised when the gateway is misconfigured for a real (paid/free) mode."""


# Cheap/high-volume + vision → Gemini; trust-critical (term sheets, answers) →
# OpenAI; embeddings → OpenAI. Switch ANSWER/STRUCTURED to provider "deepseek"
# (model "deepseek-chat") only after the Phase 2/3 evals prove it holds the
# citation + no-recommendation rules, and only on a Western no-training host.
ROUTE_DEFAULTS: dict[Route, dict[str, Any]] = {
    Route.CLASSIFY: {
        "provider": "gemini",
        "model": "gemini-2.5-flash-lite",
        "max_tokens": 512,
        "temperature": 0.0,
    },
    Route.RESOLVE: {
        "provider": "gemini",
        "model": "gemini-2.5-flash-lite",
        "max_tokens": 512,
        "temperature": 0.0,
    },
    Route.RERANK: {
        "provider": "gemini",
        "model": "gemini-2.5-flash-lite",
        "max_tokens": 1024,
        "temperature": 0.0,
    },
    Route.EXTRACT: {
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "max_tokens": 2048,
        "temperature": 0.0,
    },
    Route.VISION: {
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "max_tokens": 4096,
        "temperature": 0.0,
    },
    Route.STRUCTURED: {
        "provider": "openai",
        "model": "gpt-5-mini",
        "max_tokens": 4096,
        "temperature": 0.0,
    },
    Route.ANSWER: {
        "provider": "openai",
        "model": "gpt-5-mini",
        "max_tokens": 2048,
        "temperature": 0.2,
    },
    Route.EMBED: {"provider": "openai", "model": "text-embedding-3-small"},
}


def _env(name: str) -> str | None:
    """Return a stripped, non-empty env value, or ``None``."""
    raw = os.environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None


def _env_int(name: str) -> int | None:
    raw = _env(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise GatewayConfigError(f"{name}={raw!r} is not a valid integer") from exc


def _env_float(name: str) -> float | None:
    raw = _env(name)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError as exc:
        raise GatewayConfigError(f"{name}={raw!r} is not a valid number") from exc


def _route_overrides(route: Route, base: dict[str, Any]) -> dict[str, Any]:
    """Apply ``ROUTE_<ROUTE>_*`` env overrides onto a copy of ``base``."""
    cfg = dict(base)
    prefix = f"ROUTE_{route.name}_"
    if (provider := _env(prefix + "PROVIDER")) is not None:
        cfg["provider"] = provider
    if (model := _env(prefix + "MODEL")) is not None:
        cfg["model"] = model
    if (max_tokens := _env_int(prefix + "MAX_TOKENS")) is not None:
        cfg["max_tokens"] = max_tokens
    if (temperature := _env_float(prefix + "TEMPERATURE")) is not None:
        cfg["temperature"] = temperature
    return cfg


def build_route_config() -> dict[Route, dict[str, Any]]:
    """Return the per-route config: defaults with ``ROUTE_<ROUTE>_*`` env wins."""
    return {route: _route_overrides(route, base) for route, base in ROUTE_DEFAULTS.items()}


def required_provider_keys(route_config: dict[Route, dict[str, Any]] | None = None) -> set[str]:
    """The set of provider key names (e.g. ``OPENAI_API_KEY``) the routes need."""
    cfg = route_config if route_config is not None else ROUTE_CONFIG
    providers = {c.get("provider") for c in cfg.values()}
    return {
        _PROVIDER_KEY_ATTR[p].upper() for p in providers if isinstance(p, str) and p in PROVIDERS
    }


def validate_gateway_config(
    settings: Any, route_config: dict[Route, dict[str, Any]] | None = None
) -> None:
    """Fail fast on a misconfigured real-mode gateway (no-op in ``mock``).

    Checks, for ``paid``/``free`` mode: every route has a known provider and a
    non-empty model id; the API key for each provider actually used is present;
    and ``EMBEDDING_DIM`` is no longer the mock dimension. Raises
    :class:`GatewayConfigError` listing every problem at once.

    Note: this is the *structural* check. It cannot tell whether a (non-empty)
    model id is real — run ``scripts/preflight.py`` to cross-check IDs live.
    """
    if getattr(settings, "gateway_mode", "mock") == "mock":
        return
    cfg = route_config if route_config is not None else build_route_config()
    errors: list[str] = []

    providers_used: set[str] = set()
    for route, rc in cfg.items():
        provider = rc.get("provider")
        model = rc.get("model")
        if provider not in PROVIDERS:
            errors.append(
                f"route '{route}': invalid provider {provider!r} "
                f"(expected one of {sorted(PROVIDERS)})"
            )
        else:
            providers_used.add(provider)
        if not model or not str(model).strip():
            errors.append(f"route '{route}': empty model id (set ROUTE_{route.name}_MODEL)")

    for provider in sorted(providers_used):
        attr = _PROVIDER_KEY_ATTR[provider]
        if not getattr(settings, attr, None):
            errors.append(
                f"{attr.upper()} is required: a route uses provider "
                f"'{provider}' but the key is empty"
            )

    if getattr(settings, "embedding_dim", _MOCK_EMBEDDING_DIM) == _MOCK_EMBEDDING_DIM:
        errors.append(
            f"EMBEDDING_DIM is still {_MOCK_EMBEDDING_DIM} (the mock dimension); set it to your "
            "real embedding size (e.g. 1536 for text-embedding-3-small) and re-embed"
        )

    if errors:
        joined = "\n  - ".join(errors)
        mode = settings.gateway_mode
        raise GatewayConfigError(
            f"Invalid gateway configuration for GATEWAY_MODE={mode!r}:\n  - {joined}"
        )


#: Built once at import from the defaults + current env. The :class:`Gateway`
#: rebuilds its own copy per instance (so ``reset_gateway()`` picks up env
#: changes); this module-level value backs callers that want the static view.
ROUTE_CONFIG: dict[Route, dict[str, Any]] = build_route_config()
