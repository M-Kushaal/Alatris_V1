"""align schema to LLD DDL

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-07 00:00:00.000000

Brings the schema into line with the LLD DDL on four points that drifted in the
Phase 0 build:

1. ``workspace_id`` becomes NOT NULL on every table (LLD: ``workspace_id UUID
   NOT NULL``). Existing rows are stamped with the single-workspace default id;
   the application supplies it via a Python-side column default thereafter.
2. ``item_entity_links.confidence`` becomes NOT NULL (LLD: ``confidence REAL
   NOT NULL``).
3. ``deal_participants.first_seen_at`` becomes NOT NULL with a ``now()`` server
   default (LLD: ``first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()``).
4. ``items.source_ref`` becomes nullable and its plain UNIQUE(source, source_ref)
   constraint is replaced by a PARTIAL unique index
   ``WHERE source_ref IS NOT NULL`` (LLD: ``uq_items_source``). This lets manual
   uploads, which have no provider id, leave ``source_ref`` NULL.

Self-contained (no imports from app models), per Alembic convention.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# v1 single-workspace default; mirrors models.base.DEFAULT_WORKSPACE_ID.
DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"

# Every table carries workspace_id (via the shared TimestampMixin columns).
WORKSPACE_TABLES: tuple[str, ...] = (
    "entities",
    "items",
    "item_entity_links",
    "chunks",
    "entity_aliases",
    "conversation_subscriptions",
    "deal_participants",
    "scope_suggestions",
    "sync_state",
)


def upgrade() -> None:
    # 1. workspace_id -> NOT NULL on every table (backfill nulls first).
    for table in WORKSPACE_TABLES:
        op.execute(
            sa.text(
                f"UPDATE {table} SET workspace_id = :wid WHERE workspace_id IS NULL"
            ).bindparams(sa.bindparam("wid", value=DEFAULT_WORKSPACE_ID, type_=sa.Uuid()))
        )
        op.alter_column(
            table,
            "workspace_id",
            existing_type=postgresql.UUID(as_uuid=True),
            nullable=False,
        )

    # 2. item_entity_links.confidence -> NOT NULL.
    op.execute(sa.text("UPDATE item_entity_links SET confidence = 0 WHERE confidence IS NULL"))
    op.alter_column(
        "item_entity_links",
        "confidence",
        existing_type=sa.Float(),
        nullable=False,
    )

    # 3. deal_participants.first_seen_at -> NOT NULL DEFAULT now().
    op.execute(
        sa.text("UPDATE deal_participants SET first_seen_at = now() WHERE first_seen_at IS NULL")
    )
    op.alter_column(
        "deal_participants",
        "first_seen_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )

    # 4. items.source_ref -> nullable; plain UNIQUE replaced by partial unique index.
    op.drop_constraint("uq_items_source_source_ref", "items", type_="unique")
    op.alter_column(
        "items",
        "source_ref",
        existing_type=sa.String(),
        nullable=True,
    )
    op.create_index(
        "uq_items_source_source_ref",
        "items",
        ["source", "source_ref"],
        unique=True,
        postgresql_where=sa.text("source_ref IS NOT NULL"),
    )


def downgrade() -> None:
    # 4. items.source_ref: restore plain UNIQUE and NOT NULL.
    op.drop_index("uq_items_source_source_ref", table_name="items")
    op.execute(sa.text("UPDATE items SET source_ref = '' WHERE source_ref IS NULL"))
    op.alter_column(
        "items",
        "source_ref",
        existing_type=sa.String(),
        nullable=False,
    )
    op.create_unique_constraint(
        "uq_items_source_source_ref",
        "items",
        ["source", "source_ref"],
    )

    # 3. deal_participants.first_seen_at: drop default, allow NULL.
    op.alter_column(
        "deal_participants",
        "first_seen_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        nullable=True,
    )

    # 2. item_entity_links.confidence: allow NULL.
    op.alter_column(
        "item_entity_links",
        "confidence",
        existing_type=sa.Float(),
        nullable=True,
    )

    # 1. workspace_id: allow NULL again on every table.
    for table in WORKSPACE_TABLES:
        op.alter_column(
            table,
            "workspace_id",
            existing_type=postgresql.UUID(as_uuid=True),
            nullable=True,
        )
