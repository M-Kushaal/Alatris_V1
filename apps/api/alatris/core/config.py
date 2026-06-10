"""Application configuration via pydantic-settings.

Reads from environment variables and an optional ``.env`` file. Secrets are
provided only through the environment; nothing sensitive is hard-coded here.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Per-route model placeholders. Each route maps to a provider/model/tier.
# tier is "F" (free) or "Q" (quality/paid). These are Phase 0 defaults and are
# overridable via the ROUTE_MODELS env var (JSON object) if needed.
DEFAULT_ROUTE_MODELS: dict[str, dict[str, str]] = {
    "classify": {"provider": "mock", "model": "mock-classify", "tier": "F"},
    "extract": {"provider": "mock", "model": "mock-extract", "tier": "Q"},
    "resolve": {"provider": "mock", "model": "mock-resolve", "tier": "F"},
    "vision": {"provider": "mock", "model": "mock-vision", "tier": "Q"},
    "structured": {"provider": "mock", "model": "mock-structured", "tier": "Q"},
    "answer": {"provider": "mock", "model": "mock-answer", "tier": "Q"},
    "embed": {"provider": "mock", "model": "mock-embed", "tier": "F"},
    "rerank": {"provider": "mock", "model": "mock-rerank", "tier": "F"},
}


class Settings(BaseSettings):
    """Strongly-typed application settings.

    Values are loaded from the process environment and an optional ``.env``
    file at the working directory root.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Datastores.
    database_url: str = Field(
        default="postgresql+asyncpg://alatris:alatris@localhost:5432/alatris",
        validation_alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", validation_alias="REDIS_URL")

    # Vector store.
    qdrant_url: str = Field(default="http://localhost:6333", validation_alias="QDRANT_URL")
    qdrant_api_key: str | None = Field(default=None, validation_alias="QDRANT_API_KEY")

    # Graph store.
    neo4j_uri: str = Field(default="bolt://localhost:7687", validation_alias="NEO4J_URI")
    neo4j_enabled: bool = Field(default=False, validation_alias="NEO4J_ENABLED")

    # Object store.
    object_store_endpoint: str = Field(
        default="http://localhost:9000", validation_alias="OBJECT_STORE_ENDPOINT"
    )
    object_store_access_key: str = Field(
        default="minioadmin", validation_alias="OBJECT_STORE_ACCESS_KEY"
    )
    object_store_secret_key: str = Field(
        default="minioadmin", validation_alias="OBJECT_STORE_SECRET_KEY"
    )
    object_store_bucket: str = Field(default="alatris", validation_alias="OBJECT_STORE_BUCKET")

    # Model gateway.
    gateway_mode: str = Field(default="mock", validation_alias="GATEWAY_MODE")

    # Ingestion. "worker" enqueues processing to Celery (prod); "inline" runs the
    # pipeline in the request session (dev / tests, no broker required).
    ingest_mode: Literal["worker", "inline"] = Field(
        default="worker", validation_alias="INGEST_MODE"
    )

    # Object storage for raw item bytes. "local" writes to a directory (shared
    # volume in compose); "s3" is reserved for a MinIO/S3 backend.
    storage_backend: Literal["local", "s3"] = Field(
        default="local", validation_alias="STORAGE_BACKEND"
    )
    local_storage_dir: str = Field(
        default="./.alatris_storage", validation_alias="LOCAL_STORAGE_DIR"
    )

    # Vector store. "memory" is an in-process store (dev / tests); "qdrant" upserts
    # to a Qdrant collection. ``embedding_dim`` sizes the collection vectors.
    vector_backend: Literal["memory", "qdrant"] = Field(
        default="memory", validation_alias="VECTOR_BACKEND"
    )
    embedding_dim: int = Field(default=8, validation_alias="EMBEDDING_DIM")
    qdrant_collection: str = Field(default="chunks", validation_alias="QDRANT_COLLECTION")
    # Second collection holding unresolved entity references (Phase 3 backward scan).
    refs_collection: str = Field(default="refs", validation_alias="REFS_COLLECTION")

    # Security.
    jwt_secret: str = Field(default="change-me", validation_alias="JWT_SECRET")
    # Fernet key(s) for connection-token encryption (Phase 4). Distinct from the
    # JWT secret. Comma-separated for rotation: the first key encrypts, all keys
    # can decrypt. Empty in dev (no real tokens are stored).
    token_enc_key: str = Field(default="", validation_alias="TOKEN_ENC_KEY")
    # Shared secret a Graph/Gmail change-notification carries (clientState).
    webhook_client_state: str = Field(
        default="dev-client-state", validation_alias="WEBHOOK_CLIENT_STATE"
    )

    # Scoping (Phase 4). Default policy for newly seen deal participants.
    scoping_default_policy: Literal["auto_ingest", "suggest"] = Field(
        default="suggest", validation_alias="SCOPING_DEFAULT_POLICY"
    )

    # Connector OAuth apps (optional; empty until a real tenant is configured).
    msgraph_client_id: str = Field(default="", validation_alias="MSGRAPH_CLIENT_ID")
    msgraph_client_secret: str = Field(default="", validation_alias="MSGRAPH_CLIENT_SECRET")
    google_client_id: str = Field(default="", validation_alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(default="", validation_alias="GOOGLE_CLIENT_SECRET")
    # OAuth redirect URI — MUST be byte-identical to the one registered in Google
    # Cloud Console. Default matches the local dev route /v1/auth/google/callback.
    google_redirect_uri: str = Field(
        default="http://localhost:8000/v1/auth/google/callback",
        validation_alias="GOOGLE_REDIRECT_URI",
    )

    # Ingest / messaging.
    ingest_domain: str = Field(default="alatris.ai", validation_alias="INGEST_DOMAIN")

    # CORS. Comma-separated string in env; parsed to a list.
    cors_origins: str = Field(default="http://localhost:3000", validation_alias="CORS_ORIGINS")

    # Per-route model placeholders. Overridable wholesale via ROUTE_MODELS env (JSON).
    route_models: dict[str, dict[str, str]] = Field(
        default_factory=lambda: {k: dict(v) for k, v in DEFAULT_ROUTE_MODELS.items()},
        validation_alias="ROUTE_MODELS",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS origins as a list of trimmed, non-empty strings."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()
