"""Add per-chat research mode toggle (Step 2.2.3).

Adds conversations.research_mode (bool, default false). When enabled the
assistant runs a multi-step investigation: several web searches, source
comparison and a structured report, with the higher research_max_tool_rounds
tool-round limit.

Revision ID: 0036_research_mode
Revises: 0035_image_model
Create Date: 2026-11-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0036_research_mode"
down_revision: str | None = "0035_image_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "research_mode",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("conversations", "research_mode")
