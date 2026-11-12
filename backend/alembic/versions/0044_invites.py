"""Add invite keys and account tiers (Step 2.10.1).

The ``invites`` table is the closed-beta intake: the owner creates multi-use
invite keys (until ``expires_at`` and ``max_uses``, ``0`` = unlimited) that a
new account redeems at registration. Only the SHA-256 hash and the last four
characters of the code are stored so a DB leak never exposes a usable code.
``users`` gains ``tier`` (byok|managed, default byok) and ``invite_id``
(nullable, SET NULL) recording which invite created the account. The optional
``default_token_limit`` / ``default_cost_limit`` seed the user's monthly quota
(columns from 0022_user_quotas).

Revision ID: 0044_invites
Revises: 0043_image_usage_conversation
Create Date: 2026-11-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0044_invites"
down_revision: str | None = "0043_image_usage_conversation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "invites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("code_hint", sa.String(length=8), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("tier", sa.String(length=16), nullable=False, server_default="byok"),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("used_count", sa.Integer(), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.Column("default_token_limit", sa.Integer(), nullable=True),
        sa.Column("default_cost_limit", sa.Numeric(12, 6), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invites_code_hash", "invites", ["code_hash"], unique=True)
    op.create_index("ix_invites_created_by", "invites", ["created_by"])
    op.create_index("ix_invites_created_at", "invites", ["created_at"])

    op.add_column(
        "users", sa.Column("tier", sa.String(length=16), nullable=False, server_default="byok")
    )
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("invite_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_users_invite_id",
            "invites",
            ["invite_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_users_invite_id", ["invite_id"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_invite_id")
        batch_op.drop_constraint("fk_users_invite_id", type_="foreignkey")
        batch_op.drop_column("invite_id")
    op.drop_column("users", "tier")

    op.drop_index("ix_invites_code_hash", table_name="invites")
    op.drop_index("ix_invites_created_by", table_name="invites")
    op.drop_index("ix_invites_created_at", table_name="invites")
    op.drop_table("invites")
