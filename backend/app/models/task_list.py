from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TaskList(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A themed to-do list (Google Keep style) holding ordered items/headings.

    Each entry is a ``Task`` with ``list_id`` set and ``kind`` = ``item`` or
    ``heading`` (a plain divider line like "Понедельник" inside the list).
    """

    __tablename__ = "task_lists"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (Index("ix_task_lists_user_position", "user_id", "position"),)
