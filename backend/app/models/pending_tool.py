from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PendingTool(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A confirm-gated tool call awaiting an explicit user decision.

    When the assistant calls a ``danger: confirm`` skill, the call is recorded
    here instead of being executed. The client shows a confirmation dialog and
    resolves it through
    ``POST /conversations/{id}/pending-tools/{pid}/resolve``, which either
    executes the skill (approve) or discards it (reject). A model-supplied
    ``confirm`` argument is not consent and is discarded by the tool loop.
    """

    __tablename__ = "pending_tools"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    skill_key: Mapped[str] = mapped_column(String(64), nullable=False)
    arguments: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Human-readable action description shown in the confirmation dialog.
    summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # pending | executing | approved | rejected | failed | unknown
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # When the resolver claimed the row (pending -> executing). Used to detect a
    # stale execution after a server restart; never used as a success marker.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Human-readable outcome/error after execution.
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Actual tool output (stdout/detail) when the tool returned one.
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_pending_tools_conversation_status", "conversation_id", "status"),
        Index("ix_pending_tools_status_started_at", "status", "started_at"),
    )
