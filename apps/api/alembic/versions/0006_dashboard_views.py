"""precomputed dashboard view tables (Phase 5 §2.1)

Revision ID: 0006
Revises: 0005
Create Date: 2026-06-08 00:00:00.000000

view_buyer_pipeline, view_termsheet_matrix, view_timeline — summary tables
refreshed by a debounced worker, never computed in the request path.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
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
        "view_buyer_pipeline",
        *_common(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("buyer_entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("buyer_name", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("silent", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("silent_days", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latest_item_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("latest_snippet", sa.Text(), nullable=True),
        sa.Column("items_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_view_pipeline_deal_id"
        ),
        sa.ForeignKeyConstraint(
            ["buyer_entity_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_view_pipeline_buyer_id",
        ),
        sa.CheckConstraint(
            "status IN ('approached', 'nda_signed', 'cim_sent', 'ioi_received', "
            "'term_sheet_received', 'declined')",
            name="ck_view_buyer_pipeline_status",
        ),
    )
    op.create_index("ix_view_buyer_pipeline_deal_id", "view_buyer_pipeline", ["deal_id"])

    op.create_table(
        "view_termsheet_matrix",
        *_common(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("buyer_name", sa.String(), nullable=True),
        sa.Column("fields", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("sources", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "flagged_fields", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("item_ts", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_view_matrix_deal_id"
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], ondelete="CASCADE", name="fk_view_matrix_item_id"
        ),
    )
    op.create_index("ix_view_termsheet_matrix_deal_id", "view_termsheet_matrix", ["deal_id"])

    op.create_table(
        "view_timeline",
        *_common(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("item_type", sa.String(), nullable=False),
        sa.Column("sub_type", sa.String(), nullable=True),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("buyer_entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["deal_id"], ["entities.id"], ondelete="CASCADE", name="fk_view_timeline_deal_id"
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], ondelete="CASCADE", name="fk_view_timeline_item_id"
        ),
    )
    op.create_index("ix_view_timeline_deal_id", "view_timeline", ["deal_id"])
    op.create_index("ix_view_timeline_deal_ts", "view_timeline", ["deal_id", "item_ts"])


def downgrade() -> None:
    op.drop_index("ix_view_timeline_deal_ts", table_name="view_timeline")
    op.drop_index("ix_view_timeline_deal_id", table_name="view_timeline")
    op.drop_table("view_timeline")
    op.drop_index("ix_view_termsheet_matrix_deal_id", table_name="view_termsheet_matrix")
    op.drop_table("view_termsheet_matrix")
    op.drop_index("ix_view_buyer_pipeline_deal_id", table_name="view_buyer_pipeline")
    op.drop_table("view_buyer_pipeline")
