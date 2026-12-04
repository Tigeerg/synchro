"""Durable incoming queue and its executor (Stage 2.1).

A message accepted through ``POST /conversations/{id}/turns`` becomes an
:class:`AgentQueueItem` and is executed by a background worker in its own DB
session, independent of the browser's HTTP connection. Intake is idempotent
(``user_id`` + ``idempotency_key``) and a claim is a compare-and-set, so two
workers never run the same item.

Off unless ``settings.agent_message_queue_enabled`` (which requires the
execution journal, so the run can be observed). Contract:
docs/06-contracts/agent-execution-core-design.md, stage Э2.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.chat import Conversation, ConversationBranch
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services import agent_journal
from app.services.chat import _stream_reply_impl, prepare_chat
from app.services.errors import ConflictError, ValidationError
from app.services.provider_resolution import resolve_conversation_provider

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "claimed", "running")
TERMINAL_STATUSES = ("done", "failed", "cancelled")


def enabled(settings: Settings | None) -> bool:
    return bool(settings is not None and settings.agent_message_queue_enabled)


def _now() -> datetime:
    return datetime.now(UTC)


async def enqueue_turn(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    *,
    content: str,
    model: str | None = None,
    attachment_ids: list[uuid.UUID] | None = None,
    idempotency_key: str | None = None,
    branch_id: uuid.UUID | None = None,
    mode: str = "enqueue",
    kind: str = "chat",
    work_item_id: uuid.UUID | None = None,
) -> tuple[AgentQueueItem, bool]:
    """Accept a message durably. Returns ``(item, created)``.

    A repeated ``idempotency_key`` for the same user returns the existing item
    instead of creating a second task.
    """
    if mode != "enqueue":
        # `refine` (adjust the running task on a safe edge) arrives with Stage 3.
        raise ValidationError("only mode=enqueue is supported so far")

    if idempotency_key:
        existing = await session.scalar(
            select(AgentQueueItem).where(
                AgentQueueItem.user_id == user.id,
                AgentQueueItem.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.conversation_id != conversation.id or existing.branch_id != branch_id:
                raise ConflictError("idempotency key already used in another chat or branch")
            return existing, False

    item = AgentQueueItem(
        user_id=user.id,
        conversation_id=conversation.id,
        branch_id=branch_id,
        content=content,
        model=model,
        attachment_ids=[str(value) for value in (attachment_ids or [])],
        mode=mode,
        kind=kind,
        work_item_id=work_item_id,
        idempotency_key=idempotency_key,
        status="queued",
    )
    session.add(item)
    try:
        await session.commit()
    except IntegrityError:
        # Concurrent duplicate: keep exactly one row.
        await session.rollback()
        if not idempotency_key:
            raise
        existing = await session.scalar(
            select(AgentQueueItem).where(
                AgentQueueItem.user_id == user.id,
                AgentQueueItem.idempotency_key == idempotency_key,
            )
        )
        if existing is None:
            raise
        if existing.conversation_id != conversation.id or existing.branch_id != branch_id:
            raise ConflictError("idempotency key already used in another chat or branch") from None
        return existing, False
    await session.refresh(item)
    return item, True


async def queue_position(session: AsyncSession, item: AgentQueueItem) -> int:
    if item.status != "queued":
        return 0
    boundary = item.created_at
    if boundary is not None and boundary.tzinfo is not None:
        boundary = boundary.astimezone(UTC).replace(tzinfo=None)
    ahead = await session.scalar(
        select(func.count(AgentQueueItem.id)).where(
            AgentQueueItem.conversation_id == item.conversation_id,
            AgentQueueItem.status == "queued",
            AgentQueueItem.id != item.id,
            AgentQueueItem.created_at < boundary,
        )
    )
    return int(ahead or 0) + 1


def _supports_skip_locked(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


async def claim_next(
    session: AsyncSession, *, executor_id: str, conversation_id: uuid.UUID | None = None
) -> AgentQueueItem | None:
    """Claim the oldest queued item with a compare-and-set.

    PostgreSQL uses ``FOR UPDATE SKIP LOCKED`` so parallel workers do not fight;
    SQLite (single process, tests) relies on the CAS update alone.
    """
    stmt = select(AgentQueueItem).where(AgentQueueItem.status == "queued")
    # Sequential per conversation: do not start the next turn while a run is
    # active (running or waiting for the user's confirmation/answer).
    waiting = select(AgentRun.conversation_id).where(
        AgentRun.status.in_(("running", "awaiting_confirmation", "awaiting_input"))
    )
    stmt = stmt.where(AgentQueueItem.conversation_id.notin_(waiting))
    if conversation_id is not None:
        stmt = stmt.where(AgentQueueItem.conversation_id == conversation_id)
    stmt = stmt.order_by(AgentQueueItem.created_at.asc()).limit(1)
    if _supports_skip_locked(session):
        stmt = stmt.with_for_update(skip_locked=True)
    item = await session.scalar(stmt)
    if item is None:
        return None
    claimed = await session.execute(
        update(AgentQueueItem)
        .where(
            AgentQueueItem.id == item.id,
            AgentQueueItem.status == "queued",
        )
        .values(
            status="claimed",
            claimed_at=_now(),
            claimed_by=executor_id,
            attempts=AgentQueueItem.attempts + 1,
        )
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        await session.rollback()
        return None
    await session.commit()
    await session.refresh(item)
    return item


async def cancel_item(
    session: AsyncSession,
    user: User,
    conversation: Conversation,
    item_id: uuid.UUID,
) -> bool:
    """Cancel durably: queued/claimed stops before running, running stops at the
    next event boundary (the executor re-reads the item)."""
    item = await session.get(AgentQueueItem, item_id)
    if item is None or item.user_id != user.id or item.conversation_id != conversation.id:
        return False
    if item.status not in ACTIVE_STATUSES:
        return False
    item.status = "cancelled"
    item.finished_at = _now()
    if item.run_id is not None:
        run = await session.get(AgentRun, item.run_id)
        if run is not None:
            run.cancel_requested_at = _now()
    await session.commit()
    return True


async def list_items(
    session: AsyncSession, user: User, conversation: Conversation, *, limit: int = 50
) -> list[AgentQueueItem]:
    rows = await session.scalars(
        select(AgentQueueItem)
        .where(
            AgentQueueItem.user_id == user.id,
            AgentQueueItem.conversation_id == conversation.id,
        )
        .order_by(AgentQueueItem.created_at.desc())
        .limit(max(1, min(limit, 200)))
    )
    return list(rows)


async def reconcile_stale_queue(session: AsyncSession, settings: Settings) -> int:
    """Requeue items abandoned by a dead executor; fail them after max attempts."""
    cutoff = _now() - timedelta(seconds=settings.agent_queue_stale_seconds)
    rows = list(
        await session.scalars(
            select(AgentQueueItem).where(
                AgentQueueItem.status.in_(("claimed", "running")),
                AgentQueueItem.claimed_at.is_not(None),
                AgentQueueItem.claimed_at < cutoff,
            )
        )
    )
    changed = 0
    for item in rows:
        unknown_outcome = False
        if item.run_id is not None:
            run = await session.get(AgentRun, item.run_id)
            if run is not None and run.status == "unknown":
                unknown_outcome = True
            if not unknown_outcome:
                unknown_outcome = (
                    await session.scalar(
                        select(AgentToolCall.id)
                        .where(
                            AgentToolCall.run_id == item.run_id,
                            AgentToolCall.status == "unknown",
                        )
                        .limit(1)
                    )
                ) is not None
        if unknown_outcome:
            # An external action may already have happened; never auto-run it.
            item.status = "unknown"
            item.error = "результат действия неизвестен; автоматический повтор запрещён"
            item.finished_at = _now()
        elif item.attempts >= item.max_attempts:
            item.status = "failed"
            item.error = "executor stopped; attempts exhausted"
            item.finished_at = _now()
        else:
            item.status = "queued"
            item.claimed_at = None
            item.claimed_by = None
        changed += 1
    if changed:
        await session.commit()
    return changed


async def process_next(
    database,
    settings: Settings,
    provider,
    *,
    executor_id: str = "agent-queue",
    conversation_id: uuid.UUID | None = None,
    connections: dict | None = None,
) -> bool:
    """Claim and run one item. Returns True when an item was processed."""
    async with database.session_factory() as claim_session:
        item = await claim_next(
            claim_session, executor_id=executor_id, conversation_id=conversation_id
        )
        if item is None:
            return False
        item_id = item.id
    await process_item(database, settings, provider, item_id, connections=connections)
    return True


async def run_loop(database, settings: Settings, provider) -> None:
    """Background executor: process queued turns until cancelled.

    One loop per process; the deployment runs a single backend process
    (``docker-entrypoint.sh``). A multi-worker deployment is not supported with
    the queue enabled — the CAS claim still prevents double execution, but
    recovery semantics assume one owner.
    """
    executor_id = f"queue-{uuid.uuid4().hex[:8]}"
    poll = max(0.1, settings.agent_queue_poll_seconds)
    while True:
        processed = False
        try:
            processed = await process_next(database, settings, provider, executor_id=executor_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("agent queue loop iteration failed")
        if not processed:
            await asyncio.sleep(poll)


async def process_item(
    database,
    settings: Settings,
    provider,
    item_id: uuid.UUID,
    *,
    connections: dict | None = None,
) -> None:
    """Run a claimed item in an executor-owned session."""
    async with database.session_factory() as session:
        item = await session.get(AgentQueueItem, item_id)
        if item is None or item.status != "claimed":
            return
        user = await session.get(User, item.user_id)
        conversation = await session.get(Conversation, item.conversation_id)
        if user is None or conversation is None:
            item.status = "failed"
            item.error = "conversation or user missing"
            item.finished_at = _now()
            await session.commit()
            return

        if item.kind == "work_item" and item.work_item_id is not None:
            # Reuse the single executor for project work items (A3): run the
            # assignee role chain and update the work item. The helper owns its
            # own transaction, so release this session's row first.
            from app.services.project_workspace import execute_work_item_queue_item

            queue_id = item.id
            session.expunge(item)
            await execute_work_item_queue_item(database, settings, provider, queue_id)
            return

        try:
            resolved = await resolve_conversation_provider(
                session, settings, conversation, provider
            )
            branch = (
                await session.get(ConversationBranch, item.branch_id)
                if item.branch_id is not None
                else None
            )
            queue_attachments = [uuid.UUID(value) for value in (item.attachment_ids or [])]
            prepared = await prepare_chat(
                session,
                settings,
                conversation,
                ChatRequest(content=item.content, model=item.model),
                allowed_models=resolved.allowed_models,
                default_model=resolved.default_model,
                branch=branch,
                attachment_ids=tuple(queue_attachments),
            )
        except Exception:
            logger.exception("agent queue prepare failed item=%s", item_id)
            item.status = "failed"
            item.error = "не удалось подготовить запрос"
            item.finished_at = _now()
            await session.commit()
            return

        async with database.session_factory() as journal:
            run_id = await agent_journal.start_run(
                journal,
                conversation,
                user=user,
                kind="chat",
                model=prepared.model,
                branch_id=item.branch_id,
                input_message_id=prepared.user_message_id,
            )
            item.run_id = run_id
            item.status = "running"
            item.started_at = _now()
            if branch is not None:
                # Mirror the interactive branch stream so other tabs show
                # "running" while the durable executor owns the turn.
                branch.run_status = "running"
                branch.started_at = _now()
                branch.finished_at = None
            await session.commit()

            completed = False
            failed = False
            cancelled = False
            done_data: dict = {}
            seen = 0
            try:
                async for event in _stream_reply_impl(
                    session,
                    resolved.provider,
                    conversation,
                    prepared,
                    user,
                    branch,
                    settings,
                    database,
                    connections,
                    journal_run_id=run_id,
                    journal_session=journal,
                ):
                    if event.kind == "done":
                        completed = True
                        done_data = event.data or {}
                    elif event.kind == "error":
                        failed = True
                    seen += 1
                    if seen % 20 == 0:
                        await session.refresh(item)
                        if item.status == "cancelled":
                            cancelled = True
                            break
            except Exception:
                logger.exception("agent queue item failed item=%s", item_id)
                failed = True
            finally:
                await session.refresh(item)
                cancelled = cancelled or item.status == "cancelled"
                run_status = (
                    "cancelled" if cancelled else ("done" if completed and not failed else "failed")
                )
                current = await agent_journal.get_run_status(journal, run_id)
                if current in ("awaiting_confirmation", "awaiting_input"):
                    # The turn stopped at a confirmation; the run waits, the queue
                    # item itself is finished (Stage 4.3).
                    run_status = current
                usage = done_data.get("usage") or {}
                message_id = done_data.get("message_id")
                await agent_journal.finish_run(
                    journal,
                    run_id,
                    status=run_status,
                    input_tokens=int(usage.get("input_tokens") or 0),
                    output_tokens=int(usage.get("output_tokens") or 0),
                    cost_rub=float(usage.get("cost_rub") or 0.0),
                    assistant_message_id=uuid.UUID(message_id) if message_id else None,
                )
                item.status = (
                    "done"
                    if run_status in ("awaiting_confirmation", "awaiting_input")
                    else run_status
                )
                item.finished_at = _now()
                if run_status == "failed" and not item.error:
                    item.error = "execution failed"
                if branch is not None:
                    # A confirmation pause still ends this branch turn; the run
                    # itself waits for the user's decision (Stage 4.3).
                    branch.run_status = (
                        "done"
                        if run_status in ("done", "awaiting_confirmation", "awaiting_input")
                        else "failed"
                    )
                    branch.finished_at = _now()
                await session.commit()

        # Post-reply hooks (rolling summary, Flow compression, title). The
        # interactive route runs these as a background task after the stream;
        # the durable executor runs them once the run finished, so Flow notes and
        # auto-titles exist even when the browser never came back.
        if run_status == "done":
            try:
                from app.services.flow import run_post_chat_tasks

                await run_post_chat_tasks(database, resolved.provider, settings, conversation.id)
            except Exception:
                logger.exception("agent queue post-chat tasks failed item=%s", item_id)
