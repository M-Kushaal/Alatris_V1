"""Pytest fixtures for Docker-less testing.

Uses SQLite (aiosqlite), fakeredis, and Celery eager mode so the suite runs
with no external services. The DB schema is built with
``Base.metadata.create_all`` (the GIN index is Postgres-only and lives only in
the Alembic migration, so it never reaches SQLite here).
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator, Iterator

# Configure environment BEFORE importing application modules that read settings.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("GATEWAY_MODE", "mock")
# Phase 1 ingestion: process inline (no broker), local storage, in-memory vectors.
os.environ.setdefault("INGEST_MODE", "inline")
os.environ.setdefault("STORAGE_BACKEND", "local")
os.environ.setdefault("LOCAL_STORAGE_DIR", tempfile.mkdtemp(prefix="alatris-test-"))
os.environ.setdefault("VECTOR_BACKEND", "memory")
os.environ.setdefault("EMBEDDING_DIM", "8")
# Keep the suite hermetic even when a real .env (paid mode, Neo4j Aura creds, route
# overrides) is present: pin the externally-reaching toggle off so no test touches
# a live graph database. (config mirrors .env into os.environ for env-driven features.)
os.environ.setdefault("NEO4J_ENABLED", "false")
# Pin connector tenant/scope toggles so the suite doesn't inherit a real .env that's
# configured for a personal-account (drop-transcript) live connect.
os.environ.setdefault("MSGRAPH_TENANT", "common")
os.environ.setdefault("MSGRAPH_DROP_TRANSCRIPT_SCOPE", "false")

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alatris.core.db import get_session  # noqa: E402
from alatris.main import create_app  # noqa: E402
from alatris.models import Base  # noqa: E402
from alatris.routers.health import check_redis  # noqa: E402
from alatris.workers.celery_app import celery_app  # noqa: E402

# Run Celery tasks inline, no broker needed.
celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[object]:
    """Provide a fresh in-memory SQLite engine with the schema created.

    A StaticPool keeps the single in-memory database alive across connections.
    """
    from sqlalchemy.pool import StaticPool

    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine: object) -> async_sessionmaker[AsyncSession]:
    """Provide an async session factory bound to the test engine."""
    return async_sessionmaker(
        bind=engine,  # type: ignore[arg-type]
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


@pytest_asyncio.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    """Provide an httpx AsyncClient wired to the app with test overrides.

    Overrides ``get_session`` to use the SQLite session factory and
    ``check_redis`` to use fakeredis so ``/healthz`` reports redis ok.
    """
    import fakeredis.aioredis as fakeaioredis

    app = create_app()

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def override_check_redis() -> bool:
        fake = fakeaioredis.FakeRedis()
        try:
            await fake.ping()
            return True
        except Exception:
            return False
        finally:
            await fake.aclose()

    from alatris.core.auth import Principal, get_current_principal
    from alatris.models.base import DEFAULT_WORKSPACE_ID

    def override_principal() -> Principal:
        return Principal(subject="test-user", workspace_id=DEFAULT_WORKSPACE_ID)

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[check_redis] = override_check_redis
    # Inject a valid principal so endpoint tests skip the bearer-token dance; the
    # auth dependency itself is exercised directly in test_auth.py.
    app.dependency_overrides[get_current_principal] = override_principal

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def anyio_backend() -> str:
    """Force the asyncio backend for anyio-based tooling."""
    return "asyncio"


@pytest.fixture(autouse=True)
def _reset_stores() -> Iterator[None]:
    """Reset the cached object/vector stores so each test starts clean."""
    from alatris.core.spend import reset_spend_tracker
    from alatris.core.storage import reset_object_store
    from alatris.core.vectors import reset_ref_vector_store, reset_vector_store

    reset_object_store()
    reset_vector_store()
    reset_ref_vector_store()
    reset_spend_tracker()
    yield
    reset_object_store()
    reset_vector_store()
    reset_ref_vector_store()
    reset_spend_tracker()
