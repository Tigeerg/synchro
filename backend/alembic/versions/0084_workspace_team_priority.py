"""Persist descriptive project team configuration and work-item priority."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0084_workspace_team_priority"
down_revision: str | None = "0083_queue_work_item"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("workspace_team_config", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "project_work_items",
        sa.Column("priority", sa.String(16), nullable=False, server_default="normal"),
    )


def downgrade() -> None:
    op.drop_column("project_work_items", "priority")
    op.drop_column("projects", "workspace_team_config")
