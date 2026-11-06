"""Model provider labels on provider profiles.

Revision ID: 0010_model_providers
Revises: 0009_conversation_presets
Create Date: 2026-11-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_model_providers"
down_revision: str | None = "0009_conversation_presets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("provider_profiles") as batch_op:
        batch_op.add_column(
            sa.Column(
                "model_providers",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("provider_profiles") as batch_op:
        batch_op.drop_column("model_providers")
