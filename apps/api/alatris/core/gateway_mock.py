"""Deterministic, network-free responses backing the gateway in mock mode.

Mock mode never touches the network or needs an API key, so CI runs offline and
free. These canned values keep the gateway's method signatures identical to paid
mode. Note: most pipeline modules keep their OWN deterministic stand-in for mock
mode (so their existing tests stay byte-identical) and only call the real gateway
in paid mode — these mocks back the gateway's own methods, the vision route, and
direct callers.

``mock_embed`` reproduces the exact hashing-trick embedder in
:mod:`alatris.pipeline.embed`, so ``gateway.embed`` is byte-identical to the
pipeline embedder in mock mode.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
from typing import Any

from alatris.core.config import get_settings
from alatris.core.gateway_config import Route

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")

# Canned text per route (used by gateway.complete / .stream in mock mode).
_MOCK_TEXT: dict[Route, str] = {
    Route.VISION: "[mock vision]",
    Route.ANSWER: "[mock answer]",
    Route.CLASSIFY: "document",
    Route.EXTRACT: "[]",
    Route.RESOLVE: "{}",
    Route.STRUCTURED: "{}",
    Route.RERANK: '{"scores": []}',
}

# Canned JSON per route (used by gateway.complete_json in mock mode).
_MOCK_JSON: dict[Route, Any] = {
    Route.CLASSIFY: {"item_type": "document", "sub_type": "term_sheet", "data_layer": "primary"},
    Route.EXTRACT: {"entities": []},
    Route.RESOLVE: {"entity_id": None, "matches": []},
    Route.STRUCTURED: {"fields": {}},
    Route.ANSWER: {"text": "[mock answer]", "citations": []},
    Route.RERANK: {"scores": []},
    Route.VISION: {"text": "[mock vision]"},
}


def mock_complete(route: Route, user: str) -> str:
    """Return a deterministic canned completion string for ``route``."""
    return _MOCK_TEXT.get(route, "[mock]")


def mock_complete_json(route: Route) -> Any:
    """Return a deterministic canned JSON payload for ``route`` (deep-copied)."""
    return copy.deepcopy(_MOCK_JSON.get(route, {}))


def _hash_bucket(token: str, dim: int) -> int:
    digest = hashlib.sha1(token.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % dim


def mock_embed(text: str, dim: int | None = None) -> list[float]:
    """Unit-norm hashing-trick embedding (identical to pipeline.embed)."""
    dimension = dim if dim is not None else get_settings().embedding_dim
    vector = [0.0] * dimension
    for token in _TOKEN_RE.findall(text.lower()):
        vector[_hash_bucket(token, dimension)] += 1.0
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [v / norm for v in vector]
