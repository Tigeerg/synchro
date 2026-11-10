"""Add MCP task fields (tool, arguments) to the Step 3 agent task queue.

Step 3.1: agent devices route speech capabilities by running `kind=mcp` tasks:
the server forwards a tool name and an argument object instead of a shell
argv, so the agent can call its local MCP bridge without shell injection.

Revision ID: 0032_agent_task_mcp
Revises: 0031_stt_tasks
Create Date: 2026-11-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0032_agent_task_mcp"
down_revision: str | None = "0031_stt_tasks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: ordinary shell (`run`) tasks leave both NULL; MCP tasks carry
    # the tool name and a JSON argument object (never a shell string).
    op.add_column("agent_tasks", sa.Column("tool", sa.String(length=120), nullable=True))
    op.add_column("agent_tasks", sa.Column("arguments", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_tasks", "arguments")
    op.drop_column("agent_tasks", "tool")
