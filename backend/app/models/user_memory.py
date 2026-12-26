from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UserMemory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable user/project memory shared across chats (outside Flow).

    ``project_id`` is NULL for a global user fact/preference; project chats may
    store a project-scoped memory (decision/constraint of that project).
    ``normalized`` is a lowercased whitespace-normalized copy for cheap dedupe.
    """

    __tablename__ = "user_memories"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="fact")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[str] = mapped_column(String(600), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)

    __table_args__ = (Index("ix_user_memories_scope", "user_id", "project_id"),)
