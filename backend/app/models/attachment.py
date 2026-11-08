from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.chat import Conversation
    from app.models.workspace import WorkspaceFile


class ConversationAttachment(UUIDPrimaryKeyMixin, Base):
    """A project file attached to a conversation (Step 2.7.2).

    Extracted text of attached files with ``extract_status = ready`` is injected
    into the model context by ``services.chat.build_attachments_context``.
    """

    __tablename__ = "conversation_attachments"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace_files.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # The user message this attachment was sent with (Step 2.7.2, 0.35.0). NULL
    # until the first message is sent; binding is dropped when the message is
    # deleted while the attachment row itself survives.
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True, nullable=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    conversation: Mapped[Conversation] = relationship(lazy="raise")
    file: Mapped[WorkspaceFile] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "file_id", name="uq_conversation_attachments_conversation_file"
        ),
    )
