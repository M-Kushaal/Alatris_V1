"""Embedding: turn chunk text into vectors.

Phase 1 uses a deterministic, dependency-free hash embedder. It produces stable
unit vectors of the configured dimension so the vector store (incl. Qdrant cosine)
works end to end without a model or network. A real embedding provider plugs in
via the gateway ``embed`` route in a later phase; ``embed_texts`` is the seam.

The hashing is a bag-of-words feature hash (the "hashing trick"): each token is
hashed into a bucket and accumulated, then the vector is L2-normalised. Same text
→ same vector; similar text → nearby vectors. Good enough for Phase 1/2 plumbing.
"""

from __future__ import annotations

import hashlib
import math
import re

from alatris.core.config import get_settings
from alatris.core.gateway import get_gateway

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _hash_bucket(token: str, dim: int) -> int:
    digest = hashlib.sha1(token.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % dim


def embed_text(text: str, dim: int | None = None) -> list[float]:
    """Return a unit-norm hash embedding of ``text``.

    In paid/free mode the real provider runs via the gateway ``embed`` route and
    ``dim`` is ignored (the gateway uses ``settings.embedding_dim``).
    """
    if get_gateway().mode == "mock":
        dimension = dim if dim is not None else get_settings().embedding_dim
        vector = [0.0] * dimension
        for token in _TOKEN_RE.findall(text.lower()):
            vector[_hash_bucket(token, dimension)] += 1.0
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0.0:
            # Empty/symbol-only text: a fixed, valid unit vector (avoid zero norm).
            vector[0] = 1.0
            return vector
        return [v / norm for v in vector]
    return get_gateway().embed([text])[0]


def embed_texts(texts: list[str], dim: int | None = None) -> list[list[float]]:
    """Embed a batch of texts. Order is preserved.

    In paid/free mode the real provider runs via the gateway ``embed`` route and
    ``dim`` is ignored (the gateway uses ``settings.embedding_dim``).
    """
    if get_gateway().mode == "mock":
        dimension = dim if dim is not None else get_settings().embedding_dim
        return [embed_text(text, dimension) for text in texts]
    return get_gateway().embed(texts)
