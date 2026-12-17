from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Project work item lifecycle (docs/06-contracts/project-workspace-design.md §2):
# proposed -> ready -> in_progress -> review -> accepted. `hold` carries the
# orthogonal exceptions the card shows separately.
WORK_ITEM_STATUSES = ("proposed", "ready", "in_progress", "review", "accepted")
WORK_ITEM_HOLDS = ("none", "waiting_user", "blocked", "error", "cancelled")
ASSIGNEE_KINDS = ("agent", "human")
# Material classification (materials section) and the role a file plays in an item.
MATERIAL_KINDS = ("source", "working", "result", "archive")
MATERIAL_ROLES = ("source", "input", "output")
MEMBER_ROLES = ("owner", "editor", "reviewer")
SUGGESTION_KINDS = ("idea", "task", "plan_change", "decision")
SUGGESTION_STATUSES = ("open", "accepted", "dismissed")


class ProjectWorkItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A project work item: the plan. Distinct from the personal Kanban `Task`."""

    __tablename__ = "project_work_items"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    hold: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, default="normal", server_default="normal"
    )
    assignee_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # An agent key (catalog role) or a user id, depending on `assignee_kind`.
    assignee_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewer_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reviewer_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Lists of ids kept as JSON for the plan (dependencies) — small and per-item.
    dependencies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_branches.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspace_files.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("ix_project_work_items_project_status", "project_id", "status", "position"),
        Index("ix_project_work_items_project_hold", "project_id", "hold"),
    )


class ProjectWorkItemEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Saved history of one work item, independent of chat/run."""

    __tablename__ = "project_work_item_events"

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project_work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional structured payload (e.g. {"from": "review", "to": "ready"}).
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ProjectWorkItemMaterial(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Link between a work item and a project file (as source/input/output)."""

    __tablename__ = "project_work_item_materials"

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project_work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace_files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="input")

    __table_args__ = (
        UniqueConstraint("item_id", "file_id", "role", name="uq_project_work_item_material"),
    )


class ProjectMember(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A human member of a project (roles: owner/editor/reviewer)."""

    __tablename__ = "project_members"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_member"),)


class ProjectSuggestion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An idea/task/plan-change/decision captured from a chat message.

    New thoughts never change the approved plan automatically: they land here and
    are accepted separately.
    """

    __tablename__ = "project_suggestions"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="idea")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
