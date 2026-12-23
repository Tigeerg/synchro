from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AgentTuning(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """User-approved improvement instructions learned from execution traces.

    Two scopes: ``answer`` (response quality/structure) and ``skills`` (tool and
    subagent usage/economy). Stock behaviour is the absence of an active row, so
    rollback simply deactivates the current one; old rows stay for audit.
    """

    __tablename__ = "agent_tunings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (Index("ix_agent_tunings_user_kind_active", "user_id", "kind", "is_active"),)
