"""Add user-preset / user-role tables for editable presets (Idea #16).

Base preset/role prompts stay server-side; user_presets store only references
(base_preset_key, role_key) plus the user's own text (override_instructions,
extra_skills, overrides) and user_role.system_prompt. The composed prompt is
assembled at request time.

Revision ID: 0033_user_presets
Revises: 0032_agent_task_mcp
Create Date: 2026-11-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0033_user_presets"
down_revision: str | None = "0032_agent_task_mcp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_presets",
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
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("base_preset_key", sa.String(length=64), nullable=True),
        sa.Column("override_instructions", sa.Text(), nullable=True),
        sa.Column("replace_instructions", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_presets_user_id", "user_presets", ["user_id"])
    op.create_index("ix_user_presets_user_updated", "user_presets", ["user_id", "updated_at"])

    op.create_table(
        "user_preset_roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_preset_id", sa.Uuid(), nullable=False),
        sa.Column("role_key", sa.String(length=64), nullable=True),
        sa.Column("user_role_key", sa.String(length=64), nullable=True),
        sa.Column("extra_skills", sa.JSON(), nullable=False),
        sa.Column("overrides", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.ForeignKeyConstraint(["user_preset_id"], ["user_presets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_preset_roles_user_preset_id", "user_preset_roles", ["user_preset_id"])

    op.create_table(
        "user_roles",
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
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("skills", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "key", name="uq_user_roles_user_key"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    op.create_index("ix_user_roles_user_updated", "user_roles", ["user_id", "updated_at"])


def downgrade() -> None:
    op.drop_index("ix_user_roles_user_updated", table_name="user_roles")
    op.drop_index("ix_user_roles_user_id", table_name="user_roles")
    op.drop_table("user_roles")
    op.drop_index("ix_user_preset_roles_user_preset_id", table_name="user_preset_roles")
    op.drop_table("user_preset_roles")
    op.drop_index("ix_user_presets_user_updated", table_name="user_presets")
    op.drop_index("ix_user_presets_user_id", table_name="user_presets")
    op.drop_table("user_presets")
