"""Application configuration via pydantic-settings.

Reads from environment variables and an optional ``.env`` file. Secrets are
provided only through the environment; nothing sensitive is hard-coded here.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# libpq query params that asyncpg does not understand and must be dropped/translated.
_LIBPQ_ONLY_PARAMS = {"sslmode", "channel_binding"}
_SSL_REQUIRED_MODES = {"require", "verify-ca", "verify-full"}


def normalize_database_url(raw: str) -> str:
    """Coerce a provider Postgres URL into the asyncpg form this app uses.

    Managed providers (Neon, Supabase, RDS, ...) hand out ``postgresql://...``
    with libpq ``?sslmode=require&channel_binding=require``. SQLAlchemy + asyncpg
    needs the ``postgresql+asyncpg://`` driver and does not understand those libpq
    params, so this rewrites the scheme and converts ``sslmode`` to asyncpg's
    ``ssl`` (dropping ``channel_binding``). Non-Postgres URLs (e.g. SQLite) and
    URLs already on ``+asyncpg`` with no libpq params pass through unchanged.
    """
    scheme = raw.split("://", 1)[0] if "://" in raw else ""
    if scheme in ("postgres", "postgresql"):
        raw = "postgresql+asyncpg://" + raw.split("://", 1)[1]
    elif scheme != "postgresql+asyncpg":
        return raw  # sqlite, or an explicit non-asyncpg driver — leave as-is

    parts = urlsplit(raw)
    if not parts.query:
        return raw
    original = parse_qsl(parts.query, keep_blank_values=True)
    kept = [(k, v) for k, v in original if k not in _LIBPQ_ONLY_PARAMS]
    ssl_required = any(k == "sslmode" and v in _SSL_REQUIRED_MODES for k, v in original)
    if ssl_required and not any(k == "ssl" for k, _ in kept):
        kept.append(("ssl", "require"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))


# Per-route model assignment is env-driven and lives in
# :mod:`alatris.core.gateway_config` (ROUTE_DEFAULTS + ROUTE_<ROUTE>_* env vars),
# not here, so the gateway is the single source of truth for model selection.

# Resolve .env from BOTH the repo root and apps/api regardless of the process CWD
# (the app runs from apps/api but the dev .env usually lives at the repo root).
# Absolute paths make loading CWD-independent; a later file overrides an earlier
# one, so a local apps/api/.env wins over the repo-root .env. Process env vars
# still take precedence over any file (so tests/CI stay hermetic).
_CONFIG_FILE = Path(__file__).resolve()
_PARENTS = _CONFIG_FILE.parents


def _ancestor_env(levels: int) -> Path:
    """``.env`` ``levels`` directories up from this file, clamped so a shallow
    deploy layout can't IndexError. In the dev monorepo this file sits deep
    (``…/apps/api/alatris/core/config.py``); in the Docker image it's only
    ``/app/alatris/core/config.py`` (4 parents), so ``parents[4]`` would raise.
    Missing files are simply skipped by the loader below / by pydantic."""
    base = _PARENTS[levels] if levels < len(_PARENTS) else _PARENTS[-1]
    return base / ".env"


_REPO_ROOT_ENV = _ancestor_env(4)
_APP_ENV = _ancestor_env(2)


def _load_env_files_into_environ() -> None:
    """Populate ``os.environ`` from the .env files (process env always wins).

    Pydantic Settings reads the .env files itself, but several env-driven features
    read ``os.environ`` directly (gateway ROUTE_* overrides, spend MODEL_PRICE_* /
    ROUTE_*_RPM, Sentry/LOG_LEVEL). Without this, those overrides in a .env *file*
    would be silently ignored for local runs. ``setdefault`` keeps real process
    env vars (and CI/test settings) authoritative. apps/api/.env wins over the
    repo-root .env (loaded first via setdefault).
    """
    for path in (_APP_ENV, _REPO_ROOT_ENV):
        if not path.exists():
            continue
        # utf-8-sig tolerates a BOM (Windows editors/PowerShell often add one),
        # so the first key isn't corrupted into "﻿KEY".
        for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key:
                os.environ.setdefault(key, value.strip().strip('"').strip("'"))


_load_env_files_into_environ()


class Settings(BaseSettings):
    """Strongly-typed application settings.

    Values are loaded from process environment variables (highest precedence) and
    a ``.env`` file at the repo root or apps/api.
    """

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT_ENV), str(_APP_ENV)),
        env_file_encoding="utf-8-sig",  # tolerate a BOM-prefixed .env
        extra="ignore",
        case_sensitive=False,
    )

    # Datastores.
    database_url: str = Field(
        default="postgresql+asyncpg://alatris:alatris@localhost:5432/alatris",
        validation_alias="DATABASE_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", validation_alias="REDIS_URL")

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        """Accept a raw provider Postgres URL and coerce it to asyncpg form."""
        return normalize_database_url(value)

    # Vector store.
    qdrant_url: str = Field(default="http://localhost:6333", validation_alias="QDRANT_URL")
    qdrant_api_key: str | None = Field(default=None, validation_alias="QDRANT_API_KEY")

    # Graph store.
    neo4j_uri: str = Field(default="bolt://localhost:7687", validation_alias="NEO4J_URI")
    neo4j_enabled: bool = Field(default=False, validation_alias="NEO4J_ENABLED")
    # Neo4j Aura (and any auth-enabled instance) needs credentials. Empty for a
    # local no-auth bolt instance; set both for Aura (scheme neo4j+s://).
    neo4j_user: str = Field(default="neo4j", validation_alias="NEO4J_USER")
    neo4j_password: str = Field(default="", validation_alias="NEO4J_PASSWORD")
    # Target database. Classic Aura/self-hosted use "neo4j"; newer AuraDB Free
    # instances name the home database (and user) after the instance id, so this
    # is configurable rather than hard-coded.
    neo4j_database: str = Field(default="neo4j", validation_alias="NEO4J_DATABASE")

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
    # Real-model provider credentials (read in "paid"/"free" mode only). Empty in
    # mock/CI so the suite never needs a key or the network.
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    google_api_key: str | None = Field(default=None, validation_alias="GOOGLE_API_KEY")
    deepseek_api_key: str | None = Field(default=None, validation_alias="DEEPSEEK_API_KEY")
    # DeepSeek default host is China-hosted (dev/synthetic data ONLY); point at a
    # Western no-training host for real client data. See the gateway spec.
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com", validation_alias="DEEPSEEK_BASE_URL"
    )
    # Ceiling on concurrent in-flight model calls (token-bucket / semaphore).
    llm_max_concurrency: int = Field(default=8, validation_alias="LLM_MAX_CONCURRENCY")
    # Spend protection (Workstream E). Daily cost ceiling in USD across all routes;
    # 0 disables the ceiling. Per-route requests/min default; 0 disables rate limits.
    # Per-route override via ROUTE_<ROUTE>_RPM. Provider-side billing caps remain the
    # only fully reliable backstop (see README).
    daily_spend_usd: float = Field(default=0.0, validation_alias="DAILY_SPEND_USD")
    llm_rate_per_min: int = Field(default=0, validation_alias="LLM_RATE_PER_MIN")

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
    # Single-tenant session password. When set, POST /v1/auth/session requires it to
    # mint a token (the v1 login stand-in); empty = open (local dev only). A real
    # multi-user login flow is future work.
    app_password: str = Field(default="", validation_alias="APP_PASSWORD")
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
    # MS identity (Azure AD) redirect URI — byte-identical to the app registration's
    # redirect. Default matches the local dev route /v1/auth/microsoft/callback.
    msgraph_redirect_uri: str = Field(
        default="http://localhost:8000/v1/auth/microsoft/callback",
        validation_alias="MSGRAPH_REDIRECT_URI",
    )
    # Azure AD tenant for the MS identity endpoint: "common" (multi-tenant +
    # personal), "organizations", "consumers", or a specific tenant id.
    msgraph_tenant: str = Field(default="common", validation_alias="MSGRAPH_TENANT")
    # Personal Microsoft accounts (outlook.com) can't grant OnlineMeetingTranscript.Read.All
    # (work/school only) — requesting it makes their consent fail. Set this when connecting
    # a personal account so that one scope is dropped from the request (mail + OneDrive still work).
    msgraph_drop_transcript_scope: bool = Field(
        default=False, validation_alias="MSGRAPH_DROP_TRANSCRIPT_SCOPE"
    )

    # Ingest / messaging.
    ingest_domain: str = Field(default="alatris.ai", validation_alias="INGEST_DOMAIN")

    # CORS. Comma-separated string in env; parsed to a list.
    cors_origins: str = Field(default="http://localhost:3000", validation_alias="CORS_ORIGINS")

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS origins as a list of trimmed, non-empty strings."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()
