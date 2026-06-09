"""Vector store for chunk embeddings.

Qdrant holds chunk vectors keyed by ``chunks.id`` with a filterable payload
(LLD §2.1). It is a derived store, rebuildable from PostgreSQL, so an in-process
backend is used for dev/tests and the real Qdrant backend is selected by config.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from alatris.core.config import get_settings


def _coerce_point_id(raw: str) -> str | int:
    """Map an arbitrary id to a Qdrant-valid point id (UUID or unsigned int).

    Qdrant only accepts a UUID or an unsigned integer as a point id. Chunk ids are
    already UUIDs (pass through); composite ref ids like ``"<item>:<index>"`` are
    mapped deterministically to a UUIDv5 so upsert/delete stay consistent.
    """
    if isinstance(raw, int):
        return raw
    text = str(raw)
    try:
        uuid.UUID(text)
        return text
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, text))


@dataclass(frozen=True)
class VectorPoint:
    """A single upsertable point: an id, its vector, and a filterable payload."""

    id: str
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorHit:
    """A search result: the point id, its similarity score, and its payload."""

    id: str
    score: float
    payload: dict[str, Any]


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length vectors (0 if either is zero)."""
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class VectorStore(Protocol):
    """Upserts and counts chunk vectors in a named collection."""

    def upsert(self, points: list[VectorPoint]) -> int:
        """Upsert ``points``; return the number written."""
        ...

    def delete_by_item(self, item_id: str) -> int:
        """Delete all points whose payload ``item_id`` matches; return count removed."""
        ...

    def delete_ids(self, ids: list[str]) -> int:
        """Delete points by id; return the number removed."""
        ...

    def search(
        self,
        query: list[float],
        *,
        deal_id: str | None = None,
        limit: int = 20,
        item_type: str | None = None,
        sub_type: str | None = None,
        data_layer: str | None = None,
        entity_ids: list[str] | None = None,
    ) -> list[VectorHit]:
        """Return the ``limit`` nearest points, filtered by deal/type/layer/entity."""
        ...

    def count(self) -> int:
        """Return the total number of stored points."""
        ...

    def existing_shas(self, ids: list[str]) -> dict[str, str]:
        """Return ``{id: text_sha256}`` for the given ids that are present.

        Used by the re-embed job to skip chunks whose text is unchanged.
        """
        ...


class InMemoryVectorStore:
    """Process-local dict-backed vector store. Not persistent; fine for dev/tests."""

    def __init__(self) -> None:
        self._points: dict[str, VectorPoint] = {}

    def upsert(self, points: list[VectorPoint]) -> int:
        for point in points:
            self._points[point.id] = point
        return len(points)

    def delete_by_item(self, item_id: str) -> int:
        to_remove = [pid for pid, p in self._points.items() if p.payload.get("item_id") == item_id]
        for pid in to_remove:
            del self._points[pid]
        return len(to_remove)

    def delete_ids(self, ids: list[str]) -> int:
        removed = 0
        for pid in ids:
            if pid in self._points:
                del self._points[pid]
                removed += 1
        return removed

    def search(
        self,
        query: list[float],
        *,
        deal_id: str | None = None,
        limit: int = 20,
        item_type: str | None = None,
        sub_type: str | None = None,
        data_layer: str | None = None,
        entity_ids: list[str] | None = None,
    ) -> list[VectorHit]:
        hits: list[VectorHit] = []
        wanted_entities = set(entity_ids) if entity_ids else None
        for point in self._points.values():
            payload = point.payload
            if deal_id is not None and deal_id not in (payload.get("deal_ids") or []):
                continue
            if item_type is not None and payload.get("item_type") != item_type:
                continue
            if sub_type is not None and payload.get("sub_type") != sub_type:
                continue
            if data_layer is not None and payload.get("data_layer") != data_layer:
                continue
            if wanted_entities is not None and not wanted_entities.intersection(
                payload.get("entity_ids") or []
            ):
                continue
            hits.append(VectorHit(point.id, _cosine(query, point.vector), payload))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:limit]

    def count(self) -> int:
        return len(self._points)

    def existing_shas(self, ids: list[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        for pid in ids:
            point = self._points.get(pid)
            if point is not None:
                sha = point.payload.get("text_sha256")
                if isinstance(sha, str):
                    result[pid] = sha
        return result


class QdrantVectorStore:
    """Qdrant-backed store. Lazily imports ``qdrant_client`` so it is only required
    when ``vector_backend=qdrant``. Ensures the collection exists on first use.
    """

    # Payload fields we filter or delete on; Qdrant requires an index for each.
    _INDEXED_FIELDS = ("item_id", "deal_ids", "entity_ids", "item_type", "sub_type", "data_layer")

    def __init__(self, url: str, collection: str, dim: int, api_key: str | None = None) -> None:
        from qdrant_client import QdrantClient
        from qdrant_client.http import models as qmodels

        self._qmodels = qmodels
        self._collection = collection
        self._client = QdrantClient(url=url, api_key=api_key or None)
        existing = {c.name for c in self._client.get_collections().collections}
        if collection not in existing:
            self._client.create_collection(
                collection_name=collection,
                vectors_config=qmodels.VectorParams(size=dim, distance=qmodels.Distance.COSINE),
            )
        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        """Create keyword payload indexes (idempotent). Managed Qdrant rejects
        filtering/deleting on an unindexed field, so every filterable key needs one.
        """
        for field_name in self._INDEXED_FIELDS:
            try:
                self._client.create_payload_index(
                    collection_name=self._collection,
                    field_name=field_name,
                    field_schema=self._qmodels.PayloadSchemaType.KEYWORD,
                )
            except Exception:  # noqa: BLE001 - already exists / created concurrently
                pass

    def upsert(self, points: list[VectorPoint]) -> int:
        if not points:
            return 0
        qpoints = [
            self._qmodels.PointStruct(id=_coerce_point_id(p.id), vector=p.vector, payload=p.payload)
            for p in points
        ]
        self._client.upsert(collection_name=self._collection, points=qpoints)
        return len(points)

    def delete_by_item(self, item_id: str) -> int:
        flt = self._qmodels.Filter(
            must=[
                self._qmodels.FieldCondition(
                    key="item_id", match=self._qmodels.MatchValue(value=item_id)
                )
            ]
        )
        self._client.delete(
            collection_name=self._collection,
            points_selector=self._qmodels.FilterSelector(filter=flt),
        )
        return 0  # Qdrant delete-by-filter does not return a count.

    def delete_ids(self, ids: list[str]) -> int:
        if not ids:
            return 0
        self._client.delete(
            collection_name=self._collection,
            points_selector=self._qmodels.PointIdsList(points=[_coerce_point_id(i) for i in ids]),
        )
        return len(ids)

    def search(
        self,
        query: list[float],
        *,
        deal_id: str | None = None,
        limit: int = 20,
        item_type: str | None = None,
        sub_type: str | None = None,
        data_layer: str | None = None,
        entity_ids: list[str] | None = None,
    ) -> list[VectorHit]:
        must: list[Any] = []
        if deal_id is not None:
            must.append(
                self._qmodels.FieldCondition(
                    key="deal_ids", match=self._qmodels.MatchValue(value=deal_id)
                )
            )
        for key, value in (
            ("item_type", item_type),
            ("sub_type", sub_type),
            ("data_layer", data_layer),
        ):
            if value is not None:
                must.append(
                    self._qmodels.FieldCondition(
                        key=key, match=self._qmodels.MatchValue(value=value)
                    )
                )
        if entity_ids:
            # MatchAny: keep chunks whose payload entity_ids include any requested id.
            must.append(
                self._qmodels.FieldCondition(
                    key="entity_ids", match=self._qmodels.MatchAny(any=list(entity_ids))
                )
            )
        flt = self._qmodels.Filter(must=must) if must else None
        response = self._client.query_points(
            collection_name=self._collection,
            query=query,
            query_filter=flt,
            limit=limit,
            with_payload=True,
        )
        return [VectorHit(str(p.id), p.score, dict(p.payload or {})) for p in response.points]

    def count(self) -> int:
        return self._client.count(collection_name=self._collection, exact=True).count

    def existing_shas(self, ids: list[str]) -> dict[str, str]:
        if not ids:
            return {}
        # str-keyed so a UUID-typed point id from Qdrant maps back to the original.
        by_coerced = {str(_coerce_point_id(i)): i for i in ids}
        records = self._client.retrieve(
            collection_name=self._collection,
            ids=[_coerce_point_id(i) for i in ids],
            with_payload=["text_sha256"],
            with_vectors=False,
        )
        result: dict[str, str] = {}
        for record in records:
            original = by_coerced.get(str(record.id), str(record.id))
            sha = (record.payload or {}).get("text_sha256")
            if isinstance(sha, str):
                result[original] = sha
        return result


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    """Return the process-wide vector store configured from settings."""
    global _store
    if _store is None:
        settings = get_settings()
        if settings.vector_backend == "memory":
            _store = InMemoryVectorStore()
        else:
            _store = QdrantVectorStore(
                url=settings.qdrant_url,
                collection=settings.qdrant_collection,
                dim=settings.embedding_dim,
                api_key=settings.qdrant_api_key,
            )
    return _store


def reset_vector_store() -> None:
    """Drop the cached store (used by tests to pick up overridden settings)."""
    global _store
    _store = None


_ref_store: VectorStore | None = None


def get_ref_vector_store() -> VectorStore:
    """Return the process-wide store for the ``refs`` collection (Phase 3).

    Holds unresolved entity-reference vectors that the backward scan searches; it
    is separate from the chunk collection so the two never mix.
    """
    global _ref_store
    if _ref_store is None:
        settings = get_settings()
        if settings.vector_backend == "memory":
            _ref_store = InMemoryVectorStore()
        else:
            _ref_store = QdrantVectorStore(
                url=settings.qdrant_url,
                collection=settings.refs_collection,
                dim=settings.embedding_dim,
                api_key=settings.qdrant_api_key,
            )
    return _ref_store


def reset_ref_vector_store() -> None:
    """Drop the cached refs store (tests)."""
    global _ref_store
    _ref_store = None


# -- Connectivity + dimension guard (Workstream B) ----------------------------


class DimensionMismatchError(RuntimeError):
    """The live Qdrant collection's vector size does not match ``EMBEDDING_DIM``.

    Serving searches against a mismatched collection silently corrupts retrieval,
    so this is raised at startup to force a re-embed instead of failing mid-query.
    """


def _qdrant_client(settings: Any) -> Any:
    from qdrant_client import QdrantClient

    return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)


def qdrant_reachable(settings: Any | None = None) -> bool:
    """True if Qdrant answers, or the backend is in-memory (nothing to reach)."""
    settings = settings or get_settings()
    if settings.vector_backend != "qdrant":
        return True
    try:
        _qdrant_client(settings).get_collections()
        return True
    except Exception:
        return False


def qdrant_collection_dim(settings: Any | None = None) -> int | None:
    """Return the live chunk-collection vector size, or ``None`` if absent.

    Raises on a Qdrant connection failure (the caller decides how to treat that).
    """
    settings = settings or get_settings()
    if settings.vector_backend != "qdrant":
        return None
    client = _qdrant_client(settings)
    if not client.collection_exists(settings.qdrant_collection):
        return None
    info = client.get_collection(settings.qdrant_collection)
    params = info.config.params.vectors
    # Unnamed vectors → VectorParams(size=...); named → {name: VectorParams}.
    if isinstance(params, dict):
        return next((p.size for p in params.values()), None)
    return getattr(params, "size", None)


def verify_embedding_dim(settings: Any | None = None) -> None:
    """Refuse to serve if the live collection dim differs from ``EMBEDDING_DIM``.

    No-op for the in-memory backend or when the collection does not yet exist
    (a re-embed will create it at the configured size).
    """
    settings = settings or get_settings()
    if settings.vector_backend != "qdrant":
        return
    live = qdrant_collection_dim(settings)
    if live is not None and live != settings.embedding_dim:
        raise DimensionMismatchError(
            f"Qdrant collection {settings.qdrant_collection!r} has vector size {live}, "
            f"but EMBEDDING_DIM={settings.embedding_dim}. Re-embed required: run "
            f"`uv run python scripts/reembed.py` (recreates the collection at the new size)."
        )
