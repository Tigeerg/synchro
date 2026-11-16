from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

GOAL_HORIZONS = ("week", "month", "quarter", "year")
GOAL_STATUSES = ("active", "done", "paused")


class Goal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A plan/goal a user's tasks can belong to (Step 4.5.1)."""

    __tablename__ = "goals"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    horizon: Mapped[str] = mapped_column(String(16), nullable=False, default="month")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True, nullable=True
    )

    __table_args__ = (Index("ix_goals_user_status", "user_id", "status"),)
