"""Per-route model assignment — the single place to swap models/providers.

Each model-touching route maps to a provider + model + sampling config. Provider
is one of ``gemini`` | ``openai`` | ``deepseek`` (DeepSeek is OpenAI-compatible and
shares the client class via a different base_url).

IMPORTANT: the model IDs below mirror the integration spec and are the ONLY swap
point, but provider model IDs and prices move fast — verify and pin the exact
current IDs from each provider's docs before running paid mode.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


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


# Cheap/high-volume + vision → Gemini; trust-critical (term sheets, answers) →
# OpenAI; embeddings → OpenAI. Switch ANSWER/STRUCTURED to provider "deepseek"
# (model "deepseek-chat") only after the Phase 2/3 evals prove it holds the
# citation + no-recommendation rules, and only on a Western no-training host.
ROUTE_CONFIG: dict[Route, dict[str, Any]] = {
    Route.CLASSIFY: {
        "provider": "gemini",
        "model": "gemini-flash-lite",
        "max_tokens": 512,
        "temperature": 0.0,
    },
    Route.RESOLVE: {
        "provider": "gemini",
        "model": "gemini-flash-lite",
        "max_tokens": 512,
        "temperature": 0.0,
    },
    Route.RERANK: {
        "provider": "gemini",
        "model": "gemini-flash-lite",
        "max_tokens": 1024,
        "temperature": 0.0,
    },
    Route.EXTRACT: {
        "provider": "gemini",
        "model": "gemini-flash",
        "max_tokens": 2048,
        "temperature": 0.0,
    },
    Route.VISION: {
        "provider": "gemini",
        "model": "gemini-flash",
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
