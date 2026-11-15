"""Add user_skills table for user-imported SKILL.md overlays (S2).

A user skill stores the user's own ``instruction_body`` (the text overlay),
never any base prompt. At most one of ``role_key`` / ``user_role_key`` targets
the skill; the overlay is appended server-side for chats running that agent and
``tool_allowlist`` bounds the tool set regardless of the prompt text.

Revision ID: 0055_user_skills
Revises: 0054_diagram_model
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0055_user_skills"
down_revision: str | None = "0054_diagram_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_skills",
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
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("instruction_body", sa.Text(), nullable=False),
        sa.Column("role_key", sa.String(length=64), nullable=True),
        sa.Column("user_role_key", sa.String(length=64), nullable=True),
        sa.Column("tool_allowlist", sa.JSON(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "key", name="uq_user_skills_user_key"),
    )
    op.create_index("ix_user_skills_user_id", "user_skills", ["user_id"])
    op.create_index("ix_user_skills_user_updated", "user_skills", ["user_id", "updated_at"])


def downgrade() -> None:
    op.drop_index("ix_user_skills_user_updated", table_name="user_skills")
    op.drop_index("ix_user_skills_user_id", table_name="user_skills")
    op.drop_table("user_skills")
