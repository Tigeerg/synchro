from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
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
    # Logical file versions (Step 2.7.1 §6.1, 7.6): every version is its own
    # row with the same path/name, increasing version and a shared group id.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    file_group_id: Mapped[uuid.UUID] = mapped_column(nullable=False, default=uuid.uuid4)
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspace_files.id", ondelete="SET NULL"), nullable=True
    )
    # Internal on-disk location: <user_id>/<project_id>/<file_id>. Never embeds
    # a user-supplied filename.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # Text-extraction outcome (Step 2.7.3): pending | ready | failed | unsupported.
    extract_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    extract_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Raw server-side extracted text; never returned without anonymisation.
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Anonymised text computed once at extraction time (Step P0.1). Reads on the
    # request path return this value instead of re-running ``anonymize``.
    anonymized_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Number of redactions produced when ``anonymized_text`` was computed.
    anonymized_redactions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # {pages?, chars, entries?, truncated, policy}; JSON column.
    extract_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Step 3.1 (file session): a per-file summary built once from the anonymised
    # extracted text, used in chat context instead of the whole document.
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="none", server_default="none"
    )
    summary_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Canonical block-diagram model (D2/D3): {title, direction, nodes[], edges[]}.
    # Single source of truth for a diagram attachment so the SVG/.drawio served
    # via the diagram endpoints are always regenerated fresh from this JSON.
    diagram_model: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Manual display order within the chat/project (drag-and-drop reordering).
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Project workspace (A2, docs/06-contracts/project-workspace-design.md): the
    # materials section groups files into source | working | result | archive.
    material_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="source", server_default="source"
    )

    __table_args__ = (
        Index(
            "ux_workspace_files_project_path_version",
            "project_id",
            "path",
            "version",
            unique=True,
        ),
        Index("ix_workspace_files_group", "project_id", "file_group_id"),
        Index("ix_workspace_files_user_project", "user_id", "project_id"),
        Index("ix_workspace_files_project_sort", "project_id", "sort_order"),
    )
