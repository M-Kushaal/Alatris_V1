"""connectors & scoping tables (Phase 4 §2.1)

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-08 00:00:00.000000

connections (encrypted tokens), coverage_gaps, audit_log (append-only),
ingest_addresses, metrics_daily.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID_SERVER_DEFAULT = sa.text("gen_random_uuid()")
NOW = sa.text("now()")


def _common() -> list[sa.Column]:
    return [
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_SERVER_DEFAULT,
            nullable=False,
        ),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "connections",
        *_common(),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("account_email", sa.String(), nullable=False),
        sa.Column("encrypted_tokens", sa.LargeBinary(), nullable=True),
        sa.Column("scopes", sa.String(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'active'")),
        sa.CheckConstraint("provider IN ('msgraph', 'google')", name="ck_connections_provider"),
        sa.CheckConstraint(
            "status IN ('active', 'expired', 'revoked')", name="ck_connections_status"
        ),
    )

    op.create_table(
        "coverage_gaps",
        *_common(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("ref", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_coverage_gaps_deal_id"
        ),
        sa.CheckConstraint(
            "kind IN ('meeting_no_transcript', 'thread_silent')", name="ck_coverage_gaps_kind"
        ),
    )
    op.create_index("ix_coverage_gaps_deal_id", "coverage_gaps", ["deal_id"])

    op.create_table(
        "audit_log",
        *_common(),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("target_type", sa.String(), nullable=False),
        sa.Column("target_id", sa.String(), nullable=True),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
    )

    op.create_table(
        "ingest_addresses",
        *_common(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("address", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_ingest_addresses_deal_id"
        ),
        sa.UniqueConstraint("address", name="uq_ingest_addresses_address"),
    )

    op.create_table(
        "metrics_daily",
        *_common(),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("metric", sa.String(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.UniqueConstraint("date", "metric", name="uq_metrics_daily_date_metric"),
    )


def downgrade() -> None:
    op.drop_table("metrics_daily")
    op.drop_table("ingest_addresses")
    op.drop_table("audit_log")
    op.drop_index("ix_coverage_gaps_deal_id", table_name="coverage_gaps")
    op.drop_table("coverage_gaps")
    op.drop_table("connections")
