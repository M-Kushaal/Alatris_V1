"""initial schema: 8 core tables + sync_state

Revision ID: 0001
Revises:
Create Date: 2026-06-07 00:00:00.000000

Postgres-grade DDL: gen_random_uuid() server defaults on UUID primary keys,
JSONB columns, CHECK constraints for enums, UNIQUE constraints, a GIN index on
items.metadata, and a functional LOWER index on entity_aliases.alias_text.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Server default that generates a UUID on Postgres (pgcrypto / PG13+ built-in).
UUID_SERVER_DEFAULT = sa.text("gen_random_uuid()")
NOW_SERVER_DEFAULT = sa.text("now()")


def _common_columns() -> list[sa.Column]:
    """Return the id/workspace_id/created_at/updated_at columns shared by all tables."""
    return [
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_SERVER_DEFAULT,
            nullable=False,
        ),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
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
    ]


def upgrade() -> None:
    # entities -------------------------------------------------------------
    op.create_table(
        "entities",
        *_common_columns(),
        sa.Column("entity_type", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'provisional'")),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(
            "entity_type IN ('person', 'company', 'deal')",
            name="ck_entities_entity_type",
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'provisional')",
            name="ck_entities_status",
        ),
    )

    # items ----------------------------------------------------------------
    op.create_table(
        "items",
        *_common_columns(),
        sa.Column("item_type", sa.String(), nullable=False),
        sa.Column("sub_type", sa.String(), nullable=True),
        sa.Column("data_layer", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("source_ref", sa.String(), nullable=False),
        sa.Column("file_path", sa.String(), nullable=True),
        sa.Column("content_text", sa.Text(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'processing'")),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("item_ts", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "item_type IN ('email', 'document', 'transcript')",
            name="ck_items_item_type",
        ),
        sa.CheckConstraint(
            "sub_type IS NULL OR sub_type IN "
            "('term_sheet', 'cim', 'teaser', 'nda', 'ioi', 'loi', 'model', 'research')",
            name="ck_items_sub_type",
        ),
        sa.CheckConstraint(
            "data_layer IN ('primary', 'secondary')",
            name="ck_items_data_layer",
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'ready', 'failed')",
            name="ck_items_status",
        ),
        sa.UniqueConstraint("source", "source_ref", name="uq_items_source_source_ref"),
    )
    # GIN index on items.metadata (Postgres-only; not in model metadata).
    op.create_index(
        "ix_items_metadata_gin",
        "items",
        ["metadata"],
        postgresql_using="gin",
    )

    # item_entity_links ----------------------------------------------------
    op.create_table(
        "item_entity_links",
        *_common_columns(),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("link_type", sa.String(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("review_status", sa.String(), nullable=False, server_default=sa.text("'auto'")),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            ondelete="CASCADE",
            name="fk_item_entity_links_item_id",
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_item_entity_links_entity_id",
        ),
        sa.CheckConstraint(
            "review_status IN ('auto', 'pending_review', 'confirmed', 'rejected')",
            name="ck_item_entity_links_review_status",
        ),
        sa.UniqueConstraint(
            "item_id", "entity_id", "link_type", name="uq_item_entity_links_triplet"
        ),
    )
    op.create_index("ix_item_entity_links_link_type", "item_entity_links", ["link_type"])

    # chunks ---------------------------------------------------------------
    op.create_table(
        "chunks",
        *_common_columns(),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("section_path", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], ondelete="CASCADE", name="fk_chunks_item_id"
        ),
    )

    # entity_aliases -------------------------------------------------------
    op.create_table(
        "entity_aliases",
        *_common_columns(),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("alias_text", sa.String(), nullable=False),
        sa.Column("alias_type", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_entity_aliases_entity_id",
        ),
        sa.CheckConstraint(
            "alias_type IN ('formal_name', 'email_address', 'email_domain', 'informal')",
            name="ck_entity_aliases_alias_type",
        ),
    )
    # Functional LOWER index on alias_text.
    op.create_index(
        "ix_entity_aliases_lower_alias_text",
        "entity_aliases",
        [sa.text("lower(alias_text)")],
    )

    # conversation_subscriptions ------------------------------------------
    op.create_table(
        "conversation_subscriptions",
        *_common_columns(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("mailbox", sa.String(), nullable=False),
        sa.Column("conversation_ref", sa.String(), nullable=False),
        sa.Column("subscribed_via", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_conversation_subscriptions_deal_id",
        ),
        sa.CheckConstraint(
            "provider IN ('msgraph', 'gmail')",
            name="ck_conversation_subscriptions_provider",
        ),
        sa.CheckConstraint(
            "subscribed_via IN ('bcc', 'forward', 'suggestion', 'manual')",
            name="ck_conversation_subscriptions_subscribed_via",
        ),
        sa.UniqueConstraint(
            "provider",
            "mailbox",
            "conversation_ref",
            name="uq_conversation_subscriptions_provider_mailbox_ref",
        ),
    )

    # deal_participants ----------------------------------------------------
    op.create_table(
        "deal_participants",
        *_common_columns(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("email_address", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("policy", sa.String(), nullable=False, server_default=sa.text("'suggest'")),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_deal_participants_deal_id",
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_deal_participants_entity_id",
        ),
        sa.CheckConstraint("source IN ('thread', 'manual')", name="ck_deal_participants_source"),
        sa.CheckConstraint(
            "policy IN ('auto_ingest', 'suggest')", name="ck_deal_participants_policy"
        ),
        sa.UniqueConstraint("deal_id", "email_address", name="uq_deal_participants_deal_email"),
    )

    # scope_suggestions ----------------------------------------------------
    op.create_table(
        "scope_suggestions",
        *_common_columns(),
        sa.Column("deal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("item_ref", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column(
            "preview",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'pending'")),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["entities.id"],
            ondelete="CASCADE",
            name="fk_scope_suggestions_deal_id",
        ),
        sa.CheckConstraint(
            "reason IN ('codename_match', 'participant_match', 'attachment_shape')",
            name="ck_scope_suggestions_reason",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_scope_suggestions_status",
        ),
    )

    # sync_state -----------------------------------------------------------
    op.create_table(
        "sync_state",
        *_common_columns(),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("mailbox", sa.String(), nullable=True),
        sa.Column("resource", sa.String(), nullable=False),
        sa.Column("cursor", sa.String(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("sync_state")
    op.drop_table("scope_suggestions")
    op.drop_table("deal_participants")
    op.drop_table("conversation_subscriptions")
    op.drop_index("ix_entity_aliases_lower_alias_text", table_name="entity_aliases")
    op.drop_table("entity_aliases")
    op.drop_table("chunks")
    op.drop_index("ix_item_entity_links_link_type", table_name="item_entity_links")
    op.drop_table("item_entity_links")
    op.drop_index("ix_items_metadata_gin", table_name="items")
    op.drop_table("items")
    op.drop_table("entities")
