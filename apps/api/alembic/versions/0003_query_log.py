"""query_log table (Phase 2 §2.6)

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-07 00:00:00.000000

One row per deal query with stage timings and citation-validation counts. No
answer text is stored (privacy default).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID_SERVER_DEFAULT = sa.text("gen_random_uuid()")
NOW_SERVER_DEFAULT = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "query_log",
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
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("first_token_ms", sa.Integer(), nullable=True),
        sa.Column("retrieval_ms", sa.Integer(), nullable=True),
        sa.Column("uncited_claims", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("invalid_citations", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_query_log_deal_id"
        ),
    )
    op.create_index("ix_query_log_deal_id", "query_log", ["deal_id"])


def downgrade() -> None:
    op.drop_index("ix_query_log_deal_id", table_name="query_log")
    op.drop_table("query_log")
