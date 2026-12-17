from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.chat import Conversation


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "projects"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Project workspace (A2): the project's goal on the overview screen. Kept
    # separate from `description` (short) and `instructions` (rules for the model).
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Project mode: files | code | rules. Descriptive on this Step; validated at
    # the API boundary to the frozen set.
    mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="files", server_default="files"
    )
    color: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Hidden system project (e.g. "Вложения" for chats without a project). It is
    # created and managed internally and excluded from user-facing project lists.
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # A project is a folder/group of chats; its preset/role are configured per
    # chat. A project without a preset has no roles (agent_keys == []).
    preset_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    default_agent_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Free-form project rules injected into a project chat's system context
    # (Step 2.7.2). Owned by the user through the project row.
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_keys: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Role -> model id overrides. Keys must be in agent_keys; values must be one
    # of the project provider's models (or the global list when no provider).
    agent_models: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    # Descriptive team configuration only; never used to grant tool permissions.
    workspace_team_config: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default="{}"
    )
    provider_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_profiles.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # Optional GitHub storage (Step B): when a remote is connected the project
    # content mirror can be pushed there. The token is encrypted at rest and
    # never returned by the API.
    git_remote_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    git_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    git_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="project",
        lazy="raise",
        passive_deletes=True,
    )

    __table_args__ = (Index("ix_projects_user_updated", "user_id", "updated_at"),)
