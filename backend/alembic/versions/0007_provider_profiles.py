"""Provider profiles with encrypted API keys.

Revision ID: 0007_provider_profiles
Revises: 0006_tool_runs
Create Date: 2026-11-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_provider_profiles"
down_revision: str | None = "0006_tool_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=True),
        sa.Column("api_key_encrypted", sa.Text(), nullable=True),
        sa.Column("api_key_hint", sa.String(length=8), nullable=True),
        sa.Column("models", sa.JSON(), nullable=False),
        sa.Column("default_model", sa.String(length=120), nullable=False),
        sa.Column("prices", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_provider_profiles_user_name"),
    )
    op.create_index(
        "ix_provider_profiles_user_id",
        "provider_profiles",
        ["user_id"],
        unique=False,
    )

    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("provider_profile_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_projects_provider_profile_id",
            "provider_profiles",
            ["provider_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_projects_provider_profile_id",
            ["provider_profile_id"],
            unique=False,
        )

    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(sa.Column("provider_profile_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_conversations_provider_profile_id",
            "provider_profiles",
            ["provider_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_conversations_provider_profile_id",
            ["provider_profile_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_index("ix_conversations_provider_profile_id")
        batch_op.drop_constraint(
            "fk_conversations_provider_profile_id",
            type_="foreignkey",
        )
        batch_op.drop_column("provider_profile_id")

    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_index("ix_projects_provider_profile_id")
        batch_op.drop_constraint(
            "fk_projects_provider_profile_id",
            type_="foreignkey",
        )
        batch_op.drop_column("provider_profile_id")

    op.drop_index("ix_provider_profiles_user_id", table_name="provider_profiles")
    op.drop_table("provider_profiles")
