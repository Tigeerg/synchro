"""Add nullable executors column to user_skills (S4).

A user/community skill may declare the executors it runs on (subset of
{server, device, cloud}). When a user code skill is marked device-only
(executors contains ``device`` and not ``server``), the server routes its code
execution to an online device's ``skill.run`` sandbox instead of the server.
The column is nullable with no server default so existing rows keep the default
(no marker -> never routed to a device) behavior.

Revision ID: 0056_user_skill_executors
Revises: 0055_user_skills
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0056_user_skill_executors"
down_revision: str | None = "0055_user_skills"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user_skills", sa.Column("executors", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("user_skills", "executors")
