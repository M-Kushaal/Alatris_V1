"""Connection-token encryption (Phase 4 §2.2).

OAuth tokens for connected mailboxes are stored encrypted with Fernet, never in
plaintext. Multiple keys are supported for rotation: the first key encrypts; all
keys can decrypt (``MultiFernet``). The ciphertext carries a version prefix so
the scheme can evolve.

In dev/CI no real tokens exist, so a fixed dev key is used when ``TOKEN_ENC_KEY``
is unset. Production MUST set ``TOKEN_ENC_KEY`` (comma-separated for rotation),
distinct from ``JWT_SECRET``.
"""

from __future__ import annotations

import base64
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet

from alatris.core.config import get_settings

# Version prefix so the ciphertext format/key-scheme can evolve (spec: key
# versioning in the ciphertext prefix).
_PREFIX = b"f1:"

# Dev-only fallback key (stable so a process can round-trip without config).
# NEVER used when TOKEN_ENC_KEY is set; production must set a real key.
_DEV_KEY = base64.urlsafe_b64encode(b"alatris-dev-token-key-32-bytes!!")


@lru_cache
def _cipher() -> MultiFernet:
    raw = get_settings().token_enc_key.strip()
    keys = [k.strip() for k in raw.split(",") if k.strip()] if raw else []
    fernets = [Fernet(k.encode() if isinstance(k, str) else k) for k in keys] or [Fernet(_DEV_KEY)]
    return MultiFernet(fernets)


def encrypt_token(plaintext: str) -> bytes:
    """Encrypt ``plaintext`` to a version-prefixed ciphertext blob."""
    return _PREFIX + _cipher().encrypt(plaintext.encode("utf-8"))


def decrypt_token(blob: bytes) -> str:
    """Decrypt a blob produced by :func:`encrypt_token` (any active key)."""
    if not blob.startswith(_PREFIX):
        raise ValueError("unrecognised token ciphertext version")
    return _cipher().decrypt(blob[len(_PREFIX) :]).decode("utf-8")


def rotate_token(blob: bytes) -> bytes:
    """Re-encrypt a blob under the current primary key (rotation)."""
    return encrypt_token(decrypt_token(blob))
