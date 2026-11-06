from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WorkspaceFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workspace_files"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # Logical path inside the project: docs/report.pdf (forward slashes, no
    # leading/trailing slash, no "..", no empty segments, <= 500 chars).
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    # Last segment of `path`, <= 255 chars.
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Internal on-disk location: <user_id>/<project_id>/<file_id>. Never embeds
    # a user-supplied filename.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        Index("ux_workspace_files_project_path", "project_id", "path", unique=True),
        Index("ix_workspace_files_user_project", "user_id", "project_id"),
    )
