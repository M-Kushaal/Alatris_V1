"""Declarative base, common mixin, and cross-dialect type helpers.

Types are chosen to work on BOTH PostgreSQL and SQLite so that the same models
can back Postgres in production and SQLite in Docker-less tests:

- UUID columns use :class:`sqlalchemy.Uuid` (native UUID on Postgres, CHAR(32)
  on SQLite) with a Python-side ``uuid.uuid4`` default so inserts work without
  a database function. The migration additionally applies a
  ``gen_random_uuid()`` server default on Postgres.
- JSON columns use ``JSON().with_variant(JSONB, "postgresql")`` so they map to
  JSONB on Postgres and plain JSON on SQLite.

The GIN index on ``items.metadata`` is intentionally NOT declared in model
metadata (it would break ``create_all`` on SQLite); it lives only in the
Alembic migration.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import JSON

# Cross-dialect JSON type: JSONB on Postgres, JSON elsewhere (e.g. SQLite).
JSONType = JSON().with_variant(JSONB(), "postgresql")

# Single-workspace default for v1. The schema carries ``workspace_id`` on every
# table for future multi-tenancy (LLD §1), but v1 runs exactly one workspace, so
# every row is stamped with this fixed id as a Python-side column default. When
# real multi-tenancy lands, this default is removed and the value comes from the
# authenticated principal instead.
DEFAULT_WORKSPACE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class TimestampMixin:
    """Common columns shared by every table.

    Provides ``id`` (UUID PK), ``workspace_id`` (UUID), and ``created_at`` /
    ``updated_at`` timestamps with server defaults.
    """

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), nullable=False, default=DEFAULT_WORKSPACE_ID
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
