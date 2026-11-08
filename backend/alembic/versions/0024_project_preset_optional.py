"""Make project preset and default role optional.

A project is a folder/group of chats. Its preset, role set and prompt are now
configured on each chat, so a project may have no preset at all. Both preset_key
and default_agent_key become nullable; without a preset a project carries no
roles (agent_keys is an empty list).

Revision ID: 0024_project_preset_optional
Revises: 0023_user_default_and_style
Create Date: 2026-11-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024_project_preset_optional"
down_revision: str | None = "0023_user_default_and_style"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # batch_alter_table produces a table-rebuild (SQLite) and a plain ALTER
    # (PostgreSQL), so the same code is portable between the two backends.
    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column(
            "preset_key",
            existing_type=sa.String(length=64),
            nullable=True,
        )
        batch_op.alter_column(
            "default_agent_key",
            existing_type=sa.String(length=64),
            nullable=True,
        )


def downgrade() -> None:
    # Restoring NOT NULL on PostgreSQL would require backfilling first; kept for
    # symmetry with the live schema evolution on the SQLite test path.
    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column(
            "preset_key",
            existing_type=sa.String(length=64),
            nullable=False,
        )
        batch_op.alter_column(
            "default_agent_key",
            existing_type=sa.String(length=64),
            nullable=False,
        )
