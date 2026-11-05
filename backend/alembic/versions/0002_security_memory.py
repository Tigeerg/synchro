"""Owner singleton, refresh sessions, summary usage and index cleanup.

Revision ID: 0002_security_memory
Revises: 0001_initial
Create Date: 2026-11-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_security_memory"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_owner", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "uq_users_single_owner",
        "users",
        ["is_owner"],
        unique=True,
        sqlite_where=sa.text("is_owner = 1"),
        postgresql_where=sa.text("is_owner"),
    )

    op.add_column(
        "conversations",
        sa.Column(
            "summary_input_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "summary_output_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "summary_cost_rub",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_table(
        "refresh_sessions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_jti", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("jti"),
    )
    op.create_index("ix_refresh_sessions_user_id", "refresh_sessions", ["user_id"], unique=False)

    # 0001 created unique constraints and duplicate unique/non-unique indexes.
    op.drop_index("ix_users_email", table_name="users")
    op.drop_index("ix_device_keys_key_hash", table_name="device_keys")
    op.drop_index("ix_messages_conversation_sequence", table_name="messages")


def downgrade() -> None:
    op.create_index(
        "ix_messages_conversation_sequence",
        "messages",
        ["conversation_id", "sequence"],
        unique=False,
    )
    op.create_index("ix_device_keys_key_hash", "device_keys", ["key_hash"], unique=True)
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.drop_index("ix_refresh_sessions_user_id", table_name="refresh_sessions")
    op.drop_table("refresh_sessions")

    op.drop_column("conversations", "summary_cost_rub")
    op.drop_column("conversations", "summary_output_tokens")
    op.drop_column("conversations", "summary_input_tokens")

    op.drop_index("uq_users_single_owner", table_name="users")
    op.drop_column("users", "is_owner")
