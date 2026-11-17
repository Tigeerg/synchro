from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class WorkspaceFileVersion(UUIDPrimaryKeyMixin, Base):
    """A snapshot of a generated file, kept so a regeneration can be rolled back.

    A skill that regenerates ``report.docx`` deletes the previous file. Before the
    delete we copy its bytes here so the user can restore the earlier version
    (checkpoints / откат). The row deliberately has no FK to ``workspace_files``
    so it survives the original file's deletion; it is scoped by user/project and
    optionally by the conversation that produced it.
    """

    __tablename__ = "workspace_file_versions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True
    )
    # The original workspace file id (informational; the row may be gone).
    file_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Internal on-disk location: _versions/<user>/<project>/<version_id>.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # Why the snapshot was taken (e.g. "regenerated").
    reason: Mapped[str] = mapped_column(
        String(32), nullable=False, default="regenerated", server_default="regenerated"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_file_versions_conversation", "conversation_id", "created_at"),
        Index("ix_file_versions_project", "project_id"),
    )
