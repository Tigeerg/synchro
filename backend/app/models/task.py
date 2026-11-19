from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Allowed values (kept as module constants so schemas/services agree).
TASK_PRIORITIES = ("low", "medium", "high")
TASK_STATUSES = ("open", "in_progress", "needs_info", "done")
TASK_DUE_WINDOWS = ("week", "month", "quarter")


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user's personal to-do (Step 4.5.1) — distinct from ``agent_tasks``.

    A task may carry an exact ``due_at`` or only an approximate ``due_window``
    (``week`` / ``month`` / ``quarter``) plus a free-form ``due_note``; the
    assistant must not invent a precise date from an approximate one.
    """

    __tablename__ = "tasks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_window: Mapped[str | None] = mapped_column(String(16), nullable=True)
    due_note: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # {"kind": "daily"|"weekly"|"monthly"}; detailed rules are out of scope for now.
    recurrence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # List membership (Step 4.5 "assistant hub"): a task can be a checklist item
    # or a plain heading inside a themed list.
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="item")
    list_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("task_lists.id", ondelete="CASCADE"), index=True, nullable=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Tags (#labels) and optional one-level subtask parent (Step 4.5.2).
    labels: Mapped[list | None] = mapped_column(JSON, nullable=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), index=True, nullable=True
    )
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    goal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("goals.id", ondelete="SET NULL"), index=True, nullable=True
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("events.id", ondelete="SET NULL"), index=True, nullable=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True, nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_tasks_user_status_due", "user_id", "status", "due_at"),
        Index("ix_tasks_user_due", "user_id", "due_at"),
    )
