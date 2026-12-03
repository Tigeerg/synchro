"""Agent execution journal (Stage 1.1).

Persists what happened inside a turn — run, model steps and tool calls — so the
next turn can reuse real calls/results instead of a bounded excerpt, and so a
crash between intention and result never looks like success. Off unless
``settings.agent_journal_enabled``; every helper is a safe no-op when the journal
is disabled or the run could not be created.

Contract: docs/06-contracts/agent-execution-core-design.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anyio import to_thread
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.agent_execution import (
    AgentEvent,
    AgentRun,
    AgentStep,
    AgentToolCall,
    AgentToolResult,
)
from app.models.chat import Conversation
from app.models.user import User
from app.services.usage_accrual import accrue_user_totals

logger = logging.getLogger(__name__)

# Page size for event replay; the client reconnects with `Last-Event-ID` so a
# very long run is streamed in pages, never silently truncated (Stage 3.1).
EVENT_PAGE_SIZE = 1000

UNKNOWN_CALL_RESULT = (
    "Результат неизвестен: вызов был начат, но сервер не сохранил итог "
    "(перезапуск или потеря связи). Действие не повторяется автоматически."
)
UNKNOWN_RUN_RESULT = "Запуск прерван: сервер не сохранил завершение (перезапуск или потеря связи)."

JOURNAL_ERROR_SKILLS = frozenset()  # reserved for future hook wiring


def enabled(settings: Settings | None) -> bool:
    return bool(settings is not None and settings.agent_journal_enabled)


def _now() -> datetime:
    return datetime.now(UTC)


def _as_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _digest(arguments: dict[str, Any]) -> str:
    canonical = json.dumps(
        arguments or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


async def start_run(
    session: AsyncSession,
    conversation: Conversation,
    *,
    user: User | None,
    kind: str,
    model: str,
    branch_id: uuid.UUID | None = None,
    parent_run_id: uuid.UUID | None = None,
    input_message_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Create a run row and commit it before any model or tool work starts."""
    run = AgentRun(
        user_id=user.id if user is not None else conversation.user_id,
        conversation_id=conversation.id,
        branch_id=branch_id,
        parent_run_id=parent_run_id,
        kind=kind,
        status="running",
        model=model,
        input_message_id=_as_uuid(input_message_id),
        started_at=_now(),
    )
    session.add(run)
    try:
        await session.commit()
        await session.refresh(run)
    except Exception:  # pragma: no cover - a journal failure must not break chat
        logger.exception("agent journal start_run failed")
        await session.rollback()
        return None
    return run.id


async def start_step(
    session: AsyncSession, run_id: uuid.UUID | None, index: int
) -> uuid.UUID | None:
    if run_id is None:
        return None
    step = AgentStep(run_id=run_id, index=index, status="running")
    session.add(step)
    try:
        await session.commit()
        await session.refresh(step)
    except Exception:  # pragma: no cover
        logger.exception("agent journal write failed")
        await session.rollback()
        return None
    return step.id


async def finish_step(
    session: AsyncSession,
    step_id: uuid.UUID | None,
    *,
    status: str,
    finish_reason: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_rub: float = 0.0,
    request_hash: str | None = None,
) -> None:
    if step_id is None:
        return
    step = await session.get(AgentStep, step_id)
    if step is None:
        return
    step.status = status
    step.finish_reason = finish_reason
    step.input_tokens = input_tokens
    step.output_tokens = output_tokens
    step.cost_rub = cost_rub
    step.request_hash = request_hash
    step.finished_at = _now()
    await session.commit()


async def record_call_proposed(
    session: AsyncSession,
    *,
    run_id: uuid.UUID | None,
    step_id: uuid.UUID | None,
    conversation: Conversation,
    branch_id: uuid.UUID | None,
    call_index: int,
    provider_call_id: str | None,
    skill_key: str,
    arguments: dict[str, Any],
) -> uuid.UUID | None:
    """Write the intention before the side effect and commit it."""
    if run_id is None:
        return None
    row = AgentToolCall(
        run_id=run_id,
        step_id=step_id,
        conversation_id=conversation.id,
        branch_id=branch_id,
        call_index=call_index,
        provider_call_id=(provider_call_id or None),
        skill_key=skill_key,
        arguments=arguments or {},
        args_digest=_digest(arguments or {}),
        status="proposed",
        started_at=_now(),
    )
    session.add(row)
    try:
        await session.commit()
        await session.refresh(row)
    except Exception:  # pragma: no cover
        logger.exception("agent journal write failed")
        await session.rollback()
        return None
    return row.id


async def mark_call_pending(
    session: AsyncSession, call_row_id: uuid.UUID | None, pending_tool_id: uuid.UUID | None
) -> None:
    if call_row_id is None or pending_tool_id is None:
        return
    row = await session.get(AgentToolCall, call_row_id)
    if row is None:
        return
    row.status = "awaiting_confirmation"
    row.pending_tool_id = pending_tool_id
    await session.commit()


async def mark_call_from_pending(
    session: AsyncSession,
    pending_tool_id: uuid.UUID | None,
    *,
    status: str,
    result: str | None = None,
    error: str | None = None,
    detail: str | None = None,
) -> None:
    """Close the journal row when a pending action is approved or rejected.

    Does not commit: the caller owns the transaction (the resolve route already
    commits the decision).
    """
    if pending_tool_id is None:
        return
    row = await session.scalar(
        select(AgentToolCall).where(AgentToolCall.pending_tool_id == pending_tool_id)
    )
    if row is None:
        return
    row.status = status
    if result is not None:
        row.result_preview = _bound(result, 4000)
    if error is not None:
        row.error = _bound(error, 4000)
    if detail is not None:
        row.detail = _bound(detail, 8000)
    row.finished_at = _now()


async def record_call_result(
    session: AsyncSession,
    call_row_id: uuid.UUID | None,
    *,
    settings: Settings | None,
    user_id: uuid.UUID,
    status: str,
    result: str | None = None,
    error: str | None = None,
    detail: str | None = None,
    exit_code: int | None = None,
    decision: str | None = None,
    permission_source: str | None = None,
) -> None:
    """Write the outcome after the action, storing large results by reference."""
    if call_row_id is None:
        return
    row = await session.get(AgentToolCall, call_row_id)
    if row is None:
        return
    text = result or ""
    row.status = status
    row.error = _bound(error, 4000)
    row.detail = _bound(detail, 8000)
    row.exit_code = exit_code
    if decision is not None:
        row.decision = decision
    if permission_source is not None:
        row.permission_source = permission_source
    row.result_preview = _bound(text, 4000)
    if settings is not None and text and len(text) > settings.agent_journal_result_chars:
        stored = await _store_result(settings, user_id, text)
        if stored is not None:
            session.add(
                AgentToolResult(
                    tool_call_id=row.id,
                    size=len(text.encode("utf-8")),
                    sha256=stored["sha256"],
                    storage_key=stored["storage_key"],
                    preview=_bound(text, settings.agent_journal_preview_chars),
                    mime=stored["mime"],
                )
            )
            row.result_preview = _bound(text, settings.agent_journal_preview_chars)
    row.finished_at = _now()
    await session.commit()


async def finish_run(
    session: AsyncSession,
    run_id: uuid.UUID | None,
    *,
    status: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_rub: float = 0.0,
    assistant_message_id: uuid.UUID | None = None,
    error: str | None = None,
) -> None:
    if run_id is None:
        return
    row = await session.get(AgentRun, run_id)
    if row is None:
        return
    row.status = status
    row.input_tokens = input_tokens
    row.output_tokens = output_tokens
    row.cost_rub = cost_rub
    row.assistant_message_id = _as_uuid(assistant_message_id)
    row.error = _bound(error, 4000)
    # Record usage exactly once, atomically with the run totals and the user's
    # lifetime counters: a crash before this commit loses both together instead
    # of marking usage recorded without accruing it (Stage 2.2 review).
    # Record usage exactly once, atomically: only the transaction that flips
    # `usage_recorded` accrues, so two concurrent finishers cannot double count
    # and a crash before this commit loses both together (Stage 2.2 review).
    claimed = await session.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.usage_recorded.is_(False))
        .values(usage_recorded=True)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount == 1:
        row.usage_recorded = True
        if input_tokens or output_tokens or cost_rub:
            user = await session.get(User, row.user_id)
            if user is not None:
                accrue_user_totals(user, input_tokens, output_tokens, cost_rub)
    if status == "done":
        # The durable assistant message is written; the draft is no longer needed.
        row.partial_text = None
    if status in ("awaiting_confirmation", "awaiting_input"):
        row.finished_at = None
    else:
        row.finished_at = _now()
    await session.commit()


async def save_partial(session: AsyncSession, run_id: uuid.UUID | None, text: str) -> None:
    """Checkpoint the assistant text at a safe boundary (a completed round)."""
    if run_id is None or not text:
        return
    row = await session.get(AgentRun, run_id)
    if row is None:
        return
    row.partial_text = _bound(text, 200_000)
    await session.commit()


async def set_run_status(session: AsyncSession, run_id: uuid.UUID | None, status: str) -> None:
    """Change a run's status without finishing it (e.g. awaiting confirmation)."""
    if run_id is None:
        return
    row = await session.get(AgentRun, run_id)
    if row is None:
        return
    row.status = status
    if status == "awaiting_confirmation" or status == "awaiting_input":
        row.finished_at = None
    await session.commit()


async def get_run_status(session: AsyncSession, run_id: uuid.UUID | None) -> str | None:
    if run_id is None:
        return None
    row = await session.get(AgentRun, run_id)
    return None if row is None else row.status


async def reconcile_orphaned_runs(session: AsyncSession) -> tuple[int, int]:
    """Mark runs/calls abandoned by a dead process as ``unknown``.

    A run stuck in ``running`` has no live executor (the deployment runs one
    process), so its outcome is unknown and it must not be retried automatically.
    Calls left in ``proposed``/``executing`` get the same treatment. Rows
    ``awaiting_confirmation`` are left alone: a pending tool is a valid state.
    """
    now = _now()
    runs = await session.execute(
        update(AgentRun)
        .where(AgentRun.status == "running")
        .values(status="unknown", error=UNKNOWN_RUN_RESULT, finished_at=now)
        .execution_options(synchronize_session=False)
    )
    calls = await session.execute(
        update(AgentToolCall)
        .where(AgentToolCall.status.in_(("proposed", "executing")))
        .values(status="unknown", error=UNKNOWN_CALL_RESULT, finished_at=now)
        .execution_options(synchronize_session=False)
    )
    return int(runs.rowcount or 0), int(calls.rowcount or 0)


async def history_for_model(
    session: AsyncSession,
    conversation: Conversation,
    *,
    branch_id: uuid.UUID | None,
    limit: int,
    preview_chars: int,
) -> str | None:
    """Structured tool-call history for the next request, scoped to the thread."""
    condition = [
        AgentToolCall.conversation_id == conversation.id,
        AgentToolCall.status.in_(("ok", "error", "unknown", "rejected", "awaiting_confirmation")),
    ]
    condition.append(
        AgentToolCall.branch_id.is_(None)
        if branch_id is None
        else AgentToolCall.branch_id == branch_id
    )
    rows = list(
        await session.scalars(
            select(AgentToolCall)
            .where(*condition)
            .order_by(AgentToolCall.created_at.desc(), AgentToolCall.id.desc())
            .limit(max(1, limit))
        )
    )
    if not rows:
        return None
    rows.reverse()
    blocks: list[str] = []
    for row in rows:
        arguments = _bound(_as_text(row.arguments), 600) or "{}"
        block = [f"[{row.skill_key}] {row.status}", f"args: {arguments}"]
        if row.result_preview:
            block.append(f"result: {_bound(row.result_preview, preview_chars)}")
        if row.error:
            block.append(f"error: {_bound(row.error, 800)}")
        if row.detail:
            block.append(f"detail: {_bound(row.detail, 800)}")
        if row.status == "awaiting_confirmation":
            block.append("ожидает решения пользователя")
        blocks.append("\n".join(block))
    return (
        "История инструментов этого чата (реальные вызовы и результаты, "
        "без пересказа):\n\n" + "\n\n".join(blocks)
    )


async def read_result_range(
    settings: Settings | None, storage_key: str, *, offset: int = 0, limit: int = 20000
) -> str:
    """Read a slice of a large stored tool result (byte range, decoded as UTF-8)."""
    if settings is None or not storage_key:
        return ""
    path = Path(storage_key)
    offset = max(0, offset)
    limit = max(1, limit)

    def _read() -> str:
        if not path.exists():
            return ""
        with path.open("rb") as handle:
            handle.seek(offset)
            return handle.read(limit).decode("utf-8", errors="replace")

    return await to_thread.run_sync(_read)


def _bound(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


async def _store_result(settings: Settings, user_id: uuid.UUID, text: str) -> dict[str, Any] | None:
    payload = text.encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    result_id = uuid.uuid4()
    base = Path(settings.workspace_dir) / str(user_id) / "agent-results"
    path = base / str(result_id)

    def _write() -> None:
        base.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    try:
        await to_thread.run_sync(_write)
    except OSError:  # pragma: no cover - disk failure must not break the reply
        return None
    return {"storage_key": str(path), "sha256": digest, "mime": "text/plain"}


# --- ordered run events and live subscribers (Stage 3.1) ----------------------
#
# The DB is the source of truth. Subscribers are in-process only: the supported
# deployment runs a single backend process, and a lost live event is recovered by
# the client re-reading ``GET /agent-runs/{id}/events?after=seq``.

_subscribers: dict[uuid.UUID, set[asyncio.Queue]] = {}


def subscribe(run_id: uuid.UUID) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(run_id, set()).add(queue)
    return queue


def unsubscribe(run_id: uuid.UUID, queue: asyncio.Queue) -> None:
    subscribers = _subscribers.get(run_id)
    if not subscribers:
        return
    subscribers.discard(queue)
    if not subscribers:
        _subscribers.pop(run_id, None)


def _publish(run_id: uuid.UUID, event: dict[str, Any]) -> None:
    for queue in list(_subscribers.get(run_id, ())):
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:  # pragma: no cover - unbounded queues never fill
            logger.warning("agent event subscriber queue full run=%s", run_id)


async def append_event(
    session: AsyncSession,
    run_id: uuid.UUID | None,
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> int | None:
    """Append the next ordered event for a run and notify live subscribers."""
    if run_id is None:
        return None
    row = await session.get(AgentRun, run_id)
    if row is None:
        return None
    seq = (row.last_seq or 0) + 1
    row.last_seq = seq
    session.add(AgentEvent(run_id=run_id, seq=seq, type=event_type, payload=payload or {}))
    try:
        await session.commit()
    except Exception:  # pragma: no cover - events must never break execution
        logger.exception("agent journal append_event failed run=%s", run_id)
        await session.rollback()
        return None
    event = {"seq": seq, "type": event_type, "payload": payload or {}}
    _publish(run_id, event)
    return seq


async def list_events(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    after: int = 0,
    limit: int = 1000,
) -> list[AgentEvent]:
    rows = await session.scalars(
        select(AgentEvent)
        .where(AgentEvent.run_id == run_id, AgentEvent.seq > max(0, after))
        .order_by(AgentEvent.seq.asc())
        .limit(max(1, min(limit, 5000)))
    )
    return list(rows)


async def get_owned_run(
    session: AsyncSession, user_id: uuid.UUID, run_id: uuid.UUID
) -> AgentRun | None:
    run = await session.get(AgentRun, run_id)
    if run is None or run.user_id != user_id:
        return None
    return run
