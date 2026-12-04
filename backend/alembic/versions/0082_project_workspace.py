"""Project workspace: work items, materials, team, suggestions (A2).

Revision ID: 0082_project_workspace
Revises: 0081_scheduled_prompts
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0082_project_workspace"
down_revision: str | None = "0081_scheduled_prompts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "project_work_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("goal", sa.Text(), nullable=True),
        sa.Column("expected_result", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("hold", sa.String(length=16), nullable=False),
        sa.Column("assignee_kind", sa.String(length=16), nullable=True),
        sa.Column("assignee_ref", sa.String(length=120), nullable=True),
        sa.Column("reviewer_kind", sa.String(length=16), nullable=True),
        sa.Column("reviewer_ref", sa.String(length=120), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("dependencies", sa.JSON(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("result_file_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["branch_id"], ["conversation_branches.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["result_file_id"], ["workspace_files.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_project_work_items_project_id", "project_work_items", ["project_id"])
    op.create_index("ix_project_work_items_user_id", "project_work_items", ["user_id"])
    op.create_index(
        "ix_project_work_items_project_status",
        "project_work_items",
        ["project_id", "status", "position"],
    )
    op.create_index(
        "ix_project_work_items_project_hold", "project_work_items", ["project_id", "hold"]
    )

    op.create_table(
        "project_work_item_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["item_id"], ["project_work_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_project_work_item_events_item_id", "project_work_item_events", ["item_id"])

    op.create_table(
        "project_work_item_materials",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["project_work_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["workspace_files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("item_id", "file_id", "role", name="uq_project_work_item_material"),
    )
    op.create_index(
        "ix_project_work_item_materials_item_id", "project_work_item_materials", ["item_id"]
    )
    op.create_index(
        "ix_project_work_item_materials_file_id", "project_work_item_materials", ["file_id"]
    )

    op.create_table(
        "project_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )
    op.create_index("ix_project_members_project_id", "project_members", ["project_id"])
    op.create_index("ix_project_members_user_id", "project_members", ["user_id"])

    op.create_table(
        "project_suggestions",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_project_suggestions_project_id", "project_suggestions", ["project_id"])
    op.create_index("ix_project_suggestions_user_id", "project_suggestions", ["user_id"])

    with op.batch_alter_table("workspace_files") as batch:
        batch.add_column(
            sa.Column(
                "material_kind",
                sa.String(length=16),
                server_default="source",
                nullable=False,
            )
        )

    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("goal", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("goal")

    with op.batch_alter_table("workspace_files") as batch:
        batch.drop_column("material_kind")

    op.drop_index("ix_project_suggestions_user_id", table_name="project_suggestions")
    op.drop_index("ix_project_suggestions_project_id", table_name="project_suggestions")
    op.drop_table("project_suggestions")

    op.drop_index("ix_project_members_user_id", table_name="project_members")
    op.drop_index("ix_project_members_project_id", table_name="project_members")
    op.drop_table("project_members")

    op.drop_index(
        "ix_project_work_item_materials_file_id", table_name="project_work_item_materials"
    )
    op.drop_index(
        "ix_project_work_item_materials_item_id", table_name="project_work_item_materials"
    )
    op.drop_table("project_work_item_materials")

    op.drop_index("ix_project_work_item_events_item_id", table_name="project_work_item_events")
    op.drop_table("project_work_item_events")

    op.drop_index("ix_project_work_items_project_hold", table_name="project_work_items")
    op.drop_index("ix_project_work_items_project_status", table_name="project_work_items")
    op.drop_index("ix_project_work_items_user_id", table_name="project_work_items")
    op.drop_index("ix_project_work_items_project_id", table_name="project_work_items")
    op.drop_table("project_work_items")
