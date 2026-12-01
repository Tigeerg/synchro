"""SSH server connection profiles (Step 3.7, S1).

Revision ID: 0074_server_connections
Revises: 0073_provider_rub_rate
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0074_server_connections"
down_revision = "0073_provider_rub_rate"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "server_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=120), nullable=False),
        sa.Column("auth_kind", sa.String(length=16), nullable=False),
        sa.Column("key_encrypted", sa.Text(), nullable=True),
        sa.Column("passphrase_encrypted", sa.Text(), nullable=True),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("auth_hint", sa.String(length=8), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("restrictions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_server_connections_user",
        "server_connections",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_server_connections_user", table_name="server_connections")
    op.drop_table("server_connections")
