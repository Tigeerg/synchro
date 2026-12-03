from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Project-scoped permission decisions (Stage 4). ``resource_pattern`` is a folder
# path prefix (or "") for file tools; the most specific match wins.
PERMISSION_DECISIONS = ("allow", "ask", "deny")


class ProjectToolPermission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "project_tool_permissions"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    skill_key: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_pattern: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    # Revocation keeps the row for the audit trail; revoked rows are ignored.
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "skill_key",
            "resource_pattern",
            name="uq_project_permission",
        ),
        Index(
            "ix_project_permission_lookup",
            "project_id",
            "skill_key",
            "revoked_at",
        ),
    )
