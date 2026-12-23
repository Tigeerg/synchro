from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.user import User

if TYPE_CHECKING:
    from app.models.project import Project


class MessageRole(StrEnum):
    user = "user"
    assistant = "assistant"


CONVERSATION_MODE_STANDARD = "standard"
CONVERSATION_MODE_FLOW = "flow"


conversation_tags = Table(
    "conversation_tags",
    Base.metadata,
    Column(
        "conversation_id",
        ForeignKey("conversations.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True, nullable=True
    )
    provider_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_profiles.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    agent_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    preset_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=CONVERSATION_MODE_STANDARD,
        server_default=CONVERSATION_MODE_STANDARD,
        index=True,
    )
    # Answer style for Flow chats: "brief" | "normal" | "detailed" (NULL = normal).
    style: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Free-form behaviour/presentation prompt for Flow chats (Step 2.5).
    style_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    # Per-chat image-generation model (Idea 1.3). NULL means the chat inherits
    # the platform default image model (settings.default_image_model).
    image_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_through_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    summary_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_cost_rub: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    # "Исследователь" research mode (Step 2.2.3): raises the tool-round limit and
    # injects a research instruction so the assistant runs several web searches
    # and writes a structured report with source links.
    research_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Plan/Act (stage 9): when true the assistant may only read and update the
    # plan; mutating tools are blocked until the user approves and turns it off.
    plan_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Second-pass answer critic (stage 10b): after the answer is ready, another
    # pass checks facts/calculations/code and may replace the final text.
    critic_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Focus Chain (Step 4.5 upgrade): a persistent list of plan steps the agent
    # keeps updated across turns and compaction: [{text, status}].
    plan: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # System chat hidden from the hub list (e.g. the embedded assistant chat,
    # which lives only inside the Assistant section). Still reachable by id.
    hidden: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    user: Mapped[User] = relationship(back_populates="conversations", lazy="raise")
    project: Mapped[Project | None] = relationship(back_populates="conversations", lazy="raise")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.sequence",
        lazy="raise",
    )
    tags: Mapped[list[Tag]] = relationship(
        secondary=conversation_tags,
        back_populates="conversations",
        lazy="selectin",
    )
    flow_notes: Mapped[list[FlowNote]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )

    __table_args__ = (
        Index("ix_conversations_user_updated", "user_id", "updated_at"),
        Index("ix_conversations_user_archived", "user_id", "archived"),
        Index(
            "uq_conversations_user_flow",
            "user_id",
            unique=True,
            sqlite_where=text("mode = 'flow'"),
            postgresql_where=text("mode = 'flow'"),
        ),
    )


class Message(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, native_enum=False, length=20, validate_strings=True),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # OpenCode-style ordered message parts for assistant replies (text blocks
    # interleaved with persisted tool steps). NULL for legacy messages.
    parts: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    # null -> the main thread; otherwise a branch of this conversation.
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_branches.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages", lazy="raise")

    __table_args__ = (
        # Sequence is unique per scope: main thread (branch_id NULL) and each
        # branch keep their own counter, so they never collide.
        Index(
            "uq_messages_conversation_sequence_main",
            "conversation_id",
            "sequence",
            unique=True,
            sqlite_where=text("branch_id IS NULL"),
            postgresql_where=text("branch_id IS NULL"),
        ),
        Index(
            "uq_messages_conversation_branch_sequence",
            "conversation_id",
            "branch_id",
            "sequence",
            unique=True,
            sqlite_where=text("branch_id IS NOT NULL"),
            postgresql_where=text("branch_id IS NOT NULL"),
        ),
    )


class ConversationBranch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A child thread rooted at one conversation message."""

    __tablename__ = "conversation_branches"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    parent_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="Ветка")
    # Execution state for parallel / mid-turn branches (Step 3.3 B2).
    run_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="idle", server_default="idle"
    )
    run_intent: Mapped[str | None] = mapped_column(String(16), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_conversation_branches_conversation", "conversation_id"),)


class FlowNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A long-lived fact, preference or decision extracted from a Flow chat."""

    __tablename__ = "flow_notes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    conversation: Mapped[Conversation] = relationship(back_populates="flow_notes", lazy="raise")


class Tag(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tags"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    color: Mapped[str] = mapped_column(String(20), nullable=False, default="#64748b")

    user: Mapped[User] = relationship(back_populates="tags", lazy="raise")
    conversations: Mapped[list[Conversation]] = relationship(
        secondary=conversation_tags,
        back_populates="tags",
        lazy="raise",
    )

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_tags_user_name"),)
