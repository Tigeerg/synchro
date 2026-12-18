"""Workspace file versions: version, group and replacement links (7.6a).

Revision ID: 0087_workspace_file_versions
Revises: 0086_doc_chunk_embeddings
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0087_workspace_file_versions"
down_revision: str | None = "0086_doc_chunk_embeddings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("workspace_files") as batch:
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("file_group_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("replaces_id", sa.Uuid(), nullable=True))

    op.execute("UPDATE workspace_files SET file_group_id = id WHERE file_group_id IS NULL")

    op.drop_index("ux_workspace_files_project_path", table_name="workspace_files")
    op.create_index(
        "ux_workspace_files_project_path_version",
        "workspace_files",
        ["project_id", "path", "version"],
        unique=True,
    )
    op.create_index(
        "ix_workspace_files_group",
        "workspace_files",
        ["project_id", "file_group_id"],
    )

    with op.batch_alter_table("workspace_files") as batch:
        batch.alter_column("file_group_id", existing_type=sa.Uuid(), nullable=False)
        batch.create_foreign_key(
            "fk_workspace_files_replaces_id",
            "workspace_files",
            ["replaces_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    op.drop_index("ix_workspace_files_group", table_name="workspace_files")
    op.drop_index("ux_workspace_files_project_path_version", table_name="workspace_files")

    # The pre-version schema cannot hold several rows with the same path. Keep
    # only the latest version of each logical file before restoring the old
    # unique index.
    op.execute(
        "DELETE FROM workspace_files "
        "WHERE version < ("
        "SELECT MAX(wf2.version) FROM workspace_files wf2 "
        "WHERE wf2.file_group_id = workspace_files.file_group_id"
        ")"
    )

    with op.batch_alter_table("workspace_files") as batch:
        batch.drop_constraint("fk_workspace_files_replaces_id", type_="foreignkey")
        batch.drop_column("replaces_id")
        batch.drop_column("file_group_id")
        batch.drop_column("version")

    op.create_index(
        "ux_workspace_files_project_path",
        "workspace_files",
        ["project_id", "path"],
        unique=True,
    )
