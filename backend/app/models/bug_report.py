from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

BUG_REPORT_STATUSES = ("new", "triaged", "in_progress", "fixed", "rejected")
BUG_REPORT_SEVERITIES = ("low", "medium", "high", "critical")


class BugReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user's problem report (Step 2.11.1).

    The human-readable card lives here; the heavy artifacts (masked logs,
    context JSON, report Markdown, screenshots) live in files under
    ``bug_reports_dir/<public_id>`` and are not stored in git.
    """

    __tablename__ = "bug_reports"

    public_id: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new", index=True)
    # Browser/OS, app version, URL, chat/project, last request id, client errors.
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_bug_reports_user_created", "user_id", "created_at"),
        Index("ix_bug_reports_status_created", "status", "created_at"),
    )


class BugReportFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A stored artifact of a bug report (report.md / context.json / logs.txt / screenshot)."""

    __tablename__ = "bug_report_files"

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bug_reports.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
