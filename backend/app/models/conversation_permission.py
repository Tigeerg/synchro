from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Conversation-scoped permission decisions (Stage 13a, C2). The most specific
# matching ``resource_pattern`` wins; ``expires_at`` is the seam for temporary
# rules (C3). Revoked/expired rows are kept for audit but ignored.
PERMISSION_DECISIONS = ("allow", "ask", "deny")


class ConversationToolPermission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversation_tool_permissions"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    skill_key: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_pattern: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "skill_key",
            "resource_pattern",
            name="uq_conversation_permission",
        ),
        Index(
            "ix_conversation_permission_lookup",
            "conversation_id",
            "skill_key",
            "revoked_at",
        ),
    )
