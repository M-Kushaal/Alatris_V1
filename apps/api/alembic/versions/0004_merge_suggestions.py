"""merge_suggestions table (Phase 3 §2.4)

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-07 00:00:00.000000

Proposed (never automatic) entity merges. Humans accept/reject; the pair is
unique so a rejected pair is not re-suggested.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID_SERVER_DEFAULT = sa.text("gen_random_uuid()")
NOW_SERVER_DEFAULT = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "merge_suggestions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_SERVER_DEFAULT,
            nullable=False,
        ),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=NOW_SERVER_DEFAULT,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=NOW_SERVER_DEFAULT,
            nullable=False,
        ),
        sa.Column("entity_a", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_b", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'pending'")),
        sa.ForeignKeyConstraint(
            ["entity_a"], ["entities.id"], ondelete="CASCADE", name="fk_merge_suggestions_entity_a"
        ),
        sa.ForeignKeyConstraint(
            ["entity_b"], ["entities.id"], ondelete="CASCADE", name="fk_merge_suggestions_entity_b"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_merge_suggestions_status",
        ),
        sa.UniqueConstraint("entity_a", "entity_b", name="uq_merge_suggestions_pair"),
    )
    op.create_index("ix_merge_suggestions_status", "merge_suggestions", ["status"])


def downgrade() -> None:
    op.drop_index("ix_merge_suggestions_status", table_name="merge_suggestions")
    op.drop_table("merge_suggestions")
