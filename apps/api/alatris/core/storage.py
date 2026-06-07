"""Object storage for raw item bytes.

PostgreSQL is the source of truth for metadata; the raw uploaded bytes live in an
object store, referenced by ``items.file_path``. Phase 1 ships a local-filesystem
backend (a shared volume in compose) behind a small protocol so an S3/MinIO
backend can drop in later without touching call sites.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from alatris.core.config import get_settings


class ObjectStore(Protocol):
    """Stores and retrieves opaque bytes keyed by a string path."""

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        """Persist ``data`` under ``key`` and return the stored key."""
        ...

    def get(self, key: str) -> bytes:
        """Return the bytes stored under ``key``. Raises ``FileNotFoundError`` if absent."""
        ...

    def delete(self, key: str) -> None:
        """Remove the object at ``key`` if it exists (no error if already gone)."""
        ...

    def signed_url(self, key: str, *, ttl: int = 3600) -> str:
        """Return a time-limited URL to fetch the object directly.

        Backends that serve bytes through the API (the local backend) do not sign
        URLs — the API streams them instead — and raise ``NotImplementedError``.
        """
        ...


class LocalObjectStore:
    """Filesystem-backed object store rooted at a base directory.

    Keys are treated as relative POSIX-style paths under ``base_dir``. In compose,
    ``base_dir`` is a volume shared by the api and worker containers.
    """

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        # Normalise and confine the key under base_dir (no path traversal).
        target = (self.base_dir / key).resolve()
        if not str(target).startswith(str(self.base_dir)):
            raise ValueError(f"object key escapes storage root: {key!r}")
        return target

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        return self._resolve(key).read_bytes()

    def delete(self, key: str) -> None:
        target = self._resolve(key)
        target.unlink(missing_ok=True)

    def signed_url(self, key: str, *, ttl: int = 3600) -> str:
        # The local backend has no signing; the API streams bytes via the item
        # ``/file`` (or ``/raw``) route instead of handing out a direct URL.
        raise NotImplementedError(
            "local object store serves files through the API, not via signed URLs"
        )


_store: ObjectStore | None = None


def get_object_store() -> ObjectStore:
    """Return the process-wide object store configured from settings."""
    global _store
    if _store is None:
        settings = get_settings()
        if settings.storage_backend == "local":
            _store = LocalObjectStore(settings.local_storage_dir)
        else:  # pragma: no cover - s3 backend not implemented in Phase 1
            raise NotImplementedError(
                f"storage_backend {settings.storage_backend!r} is not implemented in Phase 1"
            )
    return _store


def reset_object_store() -> None:
    """Drop the cached store (used by tests to pick up overridden settings)."""
    global _store
    _store = None
