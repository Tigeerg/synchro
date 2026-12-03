"""Run state and ordered event stream (Stage 3.1).

The DB is the source of truth; SSE is a projection the client can resume from
with ``Last-Event-ID`` (or ``?after=``). This is what lets a second device see a
task started elsewhere.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.pending_tool import PendingTool
from app.models.user import User
from app.schemas.chat import AgentEventRead, AgentRunRead
from app.services import agent_journal
from app.services.errors import NotFoundError
from app.services.pending_tools import REJECTED_RESULT

router = APIRouter(prefix="/agent-runs", tags=["agent-runs"])

TERMINAL_STATUSES = {"done", "failed", "cancelled", "unknown"}


def _run_read(run: AgentRun) -> AgentRunRead:
    return AgentRunRead(
        id=run.id,
        conversation_id=run.conversation_id,
        branch_id=run.branch_id,
        kind=run.kind,
        status=run.status,
        model=run.model,
        last_seq=run.last_seq,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_rub=float(run.cost_rub or 0),
        partial_text=run.partial_text,
        error=run.error,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def _event_line(event_type: str, seq: int, payload: dict) -> str:
    data = json.dumps(payload or {}, ensure_ascii=False)
    return f"id: {seq}\nevent: {event_type}\ndata: {data}\n\n"


async def _owned_run(session: AsyncSession, user: User, run_id: uuid.UUID) -> AgentRun:
    run = await agent_journal.get_owned_run(session, user.id, run_id)
    if run is None:
        raise NotFoundError("run not found")
    return run


@router.get("/config")
async def agent_runs_config(
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Whether the client should use the durable turn queue (Stage 3.2)."""
    return {
        "queue_enabled": bool(settings.agent_message_queue_enabled),
        "journal_enabled": bool(settings.agent_journal_enabled),
    }


@router.get("/{run_id}", response_model=AgentRunRead)
async def get_run(
    run_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentRunRead:
    run = await _owned_run(session, user, run_id)
    return _run_read(run)


@router.post("/{run_id}/cancel")
async def cancel_run(
    run_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Cancel a run durably, including one recovered without local state (Stage 3).

    Stops the queue item at the next safe boundary; an interactive request that
    already finished is a no-op.
    """
    run = await _owned_run(session, user, run_id)
    if run.status in ("awaiting_confirmation", "awaiting_input"):
        # Reject the pending action and finish the run, otherwise the chat stays
        # blocked waiting for a decision that will never come.
        now = datetime.now(UTC)
        call = await session.scalar(
            select(AgentToolCall)
            .where(AgentToolCall.run_id == run.id, AgentToolCall.pending_tool_id.is_not(None))
            .order_by(AgentToolCall.created_at.desc())
        )
        pending = (
            await session.get(PendingTool, call.pending_tool_id)
            if call is not None and call.pending_tool_id is not None
            else None
        )
        if pending is not None and pending.status == "executing":
            # The user already approved and the action is running; revoking it now
            # would lie about a side effect that may still complete.
            return {"run_id": str(run.id), "status": run.status, "cancelled": False}
        if pending is not None and pending.status == "pending":
            pending.status = "rejected"
            pending.result = REJECTED_RESULT
            pending.resolved_at = now
            await agent_journal.mark_call_from_pending(
                session, pending.id, status="rejected", error=REJECTED_RESULT
            )
        run.status = "cancelled"
        run.cancel_requested_at = now
        run.finished_at = now
        await session.commit()
        return {"run_id": str(run.id), "status": "cancelled", "cancelled": True}
    if run.status in TERMINAL_STATUSES:
        return {"run_id": str(run.id), "status": run.status, "cancelled": False}
    run.cancel_requested_at = datetime.now(UTC)
    item = await session.scalar(
        select(AgentQueueItem).where(
            AgentQueueItem.run_id == run.id,
            AgentQueueItem.status.in_(("queued", "claimed", "running")),
        )
    )
    if item is not None:
        item.status = "cancelled"
        item.finished_at = datetime.now(UTC)
    await session.commit()
    return {"run_id": str(run.id), "status": run.status, "cancelled": True}


@router.get("/{run_id}/events", response_model=list[AgentEventRead])
async def get_events(
    run_id: uuid.UUID,
    after: Annotated[int, Query(ge=0)] = 0,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[AgentEventRead]:
    await _owned_run(session, user, run_id)
    events = await agent_journal.list_events(session, run_id, after=after)
    return [
        AgentEventRead(
            seq=event.seq, type=event.type, payload=event.payload, created_at=event.created_at
        )
        for event in events
    ]


@router.get("/{run_id}/stream")
async def stream_events(
    run_id: uuid.UUID,
    request: Request,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: Annotated[int, Query(ge=0)] = 0,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> StreamingResponse:
    database = request.app.state.db
    async with database.session_factory() as check_session:
        run = await agent_journal.get_owned_run(check_session, user.id, run_id)
    if run is None:
        raise NotFoundError("run not found")
    try:
        header_cursor = int(last_event_id) if last_event_id else 0
    except ValueError:
        header_cursor = 0
    cursor_start = max(after, header_cursor)

    async def event_stream():
        cursor = cursor_start
        queue = agent_journal.subscribe(run_id)
        try:
            # Replay what is already durable so a reconnect never leaves a stale
            # status, then follow live events. Paged: a long run is never
            # truncated at one page.
            while True:
                async with database.session_factory() as replay_session:
                    page = await agent_journal.list_events(replay_session, run_id, after=cursor)
                if not page:
                    break
                for event in page:
                    cursor = event.seq
                    yield _event_line(event.type, event.seq, event.payload)
                if len(page) < agent_journal.EVENT_PAGE_SIZE:
                    break
            async with database.session_factory() as initial_session:
                current = await agent_journal.get_owned_run(initial_session, user.id, run_id)
            if current is not None and current.status in TERMINAL_STATUSES:
                # Drain everything written between the last page and the status
                # check, so a terminal stream is never short of events.
                while True:
                    async with database.session_factory() as final_session:
                        page = await agent_journal.list_events(final_session, run_id, after=cursor)
                    if not page:
                        break
                    for event in page:
                        cursor = event.seq
                        yield _event_line(event.type, event.seq, event.payload)
                    if len(page) < agent_journal.EVENT_PAGE_SIZE:
                        break
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    async with database.session_factory() as check_session:
                        fresh = await agent_journal.get_owned_run(check_session, user.id, run_id)
                    if fresh is not None and fresh.status in TERMINAL_STATUSES:
                        while True:
                            async with database.session_factory() as drain_session:
                                page = await agent_journal.list_events(
                                    drain_session, run_id, after=cursor
                                )
                            if not page:
                                break
                            for missed in page:
                                cursor = missed.seq
                                yield _event_line(missed.type, missed.seq, missed.payload)
                            if len(page) < agent_journal.EVENT_PAGE_SIZE:
                                break
                        break
                    yield ": keepalive\n\n"
                    continue
                if event["seq"] <= cursor:
                    continue
                cursor = event["seq"]
                yield _event_line(event["type"], event["seq"], event["payload"])
        finally:
            agent_journal.unsubscribe(run_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
