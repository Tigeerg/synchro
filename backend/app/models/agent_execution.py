from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

# Run lifecycle (see docs/06-contracts/agent-execution-core-design.md §5.2):
# queued -> running -> (awaiting_confirmation | awaiting_input) -> running ->
# done | failed | cancelled | unknown. `unknown` means execution started but the
# outcome was lost (restart/crash) and must never be auto-retried.
RUN_STATUSES = (
    "queued",
    "running",
    "awaiting_confirmation",
    "awaiting_input",
    "done",
    "failed",
    "cancelled",
    "unknown",
)
# Call lifecycle: proposed -> (awaiting_confirmation) -> executing -> ok | error;
# rejected/cancelled/unknown are terminal without an external result.
TOOL_CALL_STATUSES = (
    "proposed",
    "awaiting_confirmation",
    "executing",
    "ok",
    "error",
    "rejected",
    "cancelled",
    "unknown",
)


class AgentRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One accepted user request (a "task") and its lifecycle."""

    __tablename__ = "agent_runs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # NULL for the main thread; set for branch/subagent runs.
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_branches.id", ondelete="CASCADE"), nullable=True
    )
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    # chat | flow | branch | subagent | role_chain
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="chat")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    provider_profile_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    # Idempotent intake key (filled by the server queue in Stage 2).
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    input_message_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    assistant_message_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    # Checkpointed partial assistant text (Stage 2.2): written at round
    # boundaries, cleared when the turn finishes, so an interrupted turn is not
    # silently lost and the UI can show what was produced.
    partial_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Usage is accrued exactly once per run; a retried execution must not double
    # count (Stage 2.2).
    usage_recorded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_agent_runs_conversation_created", "conversation_id", "created_at"),
        Index("ix_agent_runs_status", "status"),
    )


class AgentStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One model turn inside a run."""

    __tablename__ = "agent_steps"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_rub: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_agent_steps_run_index", "run_id", "index"),)


class AgentToolResult(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A large tool result kept by reference, with a bounded preview."""

    __tablename__ = "agent_tool_results"

    tool_call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_tool_calls.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime: Mapped[str | None] = mapped_column(String(120), nullable=True)


class AgentToolCall(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One tool invocation: intention before the side effect, result after."""

    __tablename__ = "agent_tool_calls"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_steps.id", ondelete="SET NULL"), nullable=True
    )
    # Denormalized for branch-scoped history without a join.
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_branches.id", ondelete="CASCADE"), nullable=True
    )
    call_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_call_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skill_key: Mapped[str] = mapped_column(String(64), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    args_digest: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    decision: Mapped[str | None] = mapped_column(String(8), nullable=True)
    permission_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="proposed")
    pending_tool_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pending_tools.id", ondelete="SET NULL"), nullable=True
    )
    result_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_agent_tool_calls_run_index", "run_id", "call_index"),
        Index(
            "ix_agent_tool_calls_conversation_branch",
            "conversation_id",
            "branch_id",
            "created_at",
        ),
    )


QUEUE_STATUSES = ("queued", "claimed", "running", "done", "failed", "cancelled")


class AgentEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only, ordered event log for one run (Stage 3.1).

    The client can resume from the last seen ``seq``; the DB is the source of
    truth and SSE is only a projection.
    """

    __tablename__ = "agent_events"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_agent_events_run_seq"),
        Index("ix_agent_events_run_seq", "run_id", "seq"),
    )


class AgentQueueItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A durable incoming message: accepted now, executed independent of HTTP.

    Idempotent intake: ``(user_id, idempotency_key)`` is unique, so a repeated
    send (lost response, retried request) never creates a second task. The
    executor claims a row with a compare-and-set, so two workers cannot run the
    same item.
    """

    __tablename__ = "agent_message_queue"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversation_branches.id", ondelete="CASCADE"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    attachment_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # enqueue = start a new task; refine = adjust the running one on a safe edge.
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="enqueue")
    # chat = a normal user turn; work_item = run a project work item's role chain
    # (Stage A3). `work_item_id` links the queue item to its project_work_item.
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat", server_default="chat"
    )
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_work_items.id", ondelete="CASCADE"), nullable=True, index=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_agent_queue_idempotency"),
        Index("ix_agent_queue_conversation_status", "conversation_id", "status", "created_at"),
        Index("ix_agent_queue_status_created", "status", "created_at"),
    )
