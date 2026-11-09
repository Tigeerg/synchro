"""Add Flow free-form style prompt to conversations.

Revision ID: 0028_conversation_style_prompt
Revises: 0027_file_summary
Create Date: 2026-11-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0028_conversation_style_prompt"
down_revision: str | None = "0027_file_summary"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("style_prompt", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "style_prompt")
