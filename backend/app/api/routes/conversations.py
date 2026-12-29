from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.deps import get_app_settings, get_current_user, get_provider, get_session
from app.core.config import Settings
from app.models.agent_execution import AgentQueueItem, AgentRun, AgentToolCall
from app.models.chat import CONVERSATION_MODE_FLOW, Message, MessageRole
from app.models.pending_tool import PendingTool
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.chat import (
    ChainRequest,
    ChatRequest,
    ClassifyMessageRead,
    ClassifyMessageRequest,
    ContextUsageRead,
    ConversationCreate,
    ConversationList,
    ConversationRead,
    ConversationUpdate,
    MessageList,
    MovePreview,
    QueueItemRead,
    SubagentRequest,
    SummaryUpdate,
    TurnAccepted,
    TurnRequest,
    UsageRead,
)
from app.schemas.projects import ToolPermissionRead, ToolPermissionSet
from app.services import agent_journal, agent_permissions, agent_queue
from app.services.ai.base import ChatProvider, ToolCall
from app.services.chat import _execute_tool_call, _resolve_skills, prepare_chat, stream_reply
from app.services.context_compaction import compact_conversation, should_compact
from app.services.context_window import estimate_conversation_context
from app.services.conversations import (
    _reload_conversation,
    attach_tag,
    create_conversation,
    delete_conversation,
    detach_tag,
    get_owned_conversation,
    list_conversations,
    pending_chat_files,
    read_conversation,
    set_summary,
    update_conversation,
)
from app.services.errors import ConflictError, NotFoundError, ValidationError
from app.services.flow import run_post_chat_tasks
from app.services.memory import force_summarize
from app.services.messages import list_messages
from app.services.pending_tools import (
    ALL_STATUSES,
    REJECTED_RESULT,
    action_payload,
    get_action,
    list_actions,
    reconcile_stale,
)
from app.services.projects import get_owned_project
from app.services.provider_resolution import resolve_conversation_provider
from app.services.secret_guard import mask_secrets
from app.services.tool_approval import ToolApproval, action_arguments, arguments_digest
from app.services.usage import conversation_usage
from app.services.workspace import current_version_condition
from app.skills.registry import get_skill

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=ConversationList)
async def get_conversations(
    q: str | None = Query(default=None, max_length=200),
    pinned: bool | None = Query(default=None),
    archived: bool = Query(default=False),
    tag_id: uuid.UUID | None = Query(default=None),
    model: str | None = Query(default=None, max_length=120),
    project_id: uuid.UUID | None = Query(default=None),
    unassigned: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ConversationList:
    if unassigned and project_id is not None:
        raise ValidationError("project_id cannot be combined with unassigned=true")
    items, total = await list_conversations(
        session,
        user,
        query=q,
        pinned=pinned,
        archived=archived,
        tag_id=tag_id,
        model=model,
        project_id=project_id,
        unassigned=unassigned,
        limit=limit,
        offset=offset,
    )
    return ConversationList(items=items, total=total)


@router.get("/{conversation_id}/usage", response_model=UsageRead)
async def get_conversation_usage(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UsageRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await conversation_usage(session, conversation)


@router.get("/{conversation_id}/context", response_model=ContextUsageRead)
async def get_conversation_context(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ContextUsageRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    estimate = await estimate_conversation_context(session, conversation, settings)
    return ContextUsageRead(
        model=estimate.model,
        used_tokens=estimate.used_tokens,
        limit_tokens=estimate.limit_tokens,
        percent=estimate.percent,
        parts=estimate.parts,
    )


@router.post("", response_model=ConversationRead, status_code=201)
async def post_conversation(
    payload: ConversationCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ConversationRead:
    return await create_conversation(session, settings, user, payload)


@router.get("/{conversation_id}", response_model=ConversationRead)
async def get_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await read_conversation(session, conversation)


@router.patch("/{conversation_id}", response_model=ConversationRead)
async def patch_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await update_conversation(session, settings, user, conversation, payload)


@router.get("/{conversation_id}/move-preview", response_model=MovePreview)
async def preview_chat_move(
    conversation_id: uuid.UUID,
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MovePreview:
    """Tell the move dialog whether it must ask about the chat's files."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    project = await get_owned_project(session, user, project_id)
    if project.is_system:
        raise ValidationError("нельзя перенести чат в служебный проект")
    chat_files = await pending_chat_files(session, conversation)
    paths = list(
        (
            await session.scalars(
                select(WorkspaceFile.path).where(
                    WorkspaceFile.project_id == project.id,
                    current_version_condition(),
                )
            )
        ).all()
    )
    folders: set[str] = set()
    for path in paths:
        parts = path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            folders.add("/".join(parts[:index]))
    return MovePreview(
        chat_files=chat_files,
        project_has_files=bool(paths),
        project_folders=sorted(folders),
    )


@router.delete("/{conversation_id}", status_code=204)
async def remove_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await get_owned_conversation(session, user, conversation_id)
    await delete_conversation(session, conversation)


@router.put("/{conversation_id}/summary", response_model=ConversationRead)
async def put_summary(
    conversation_id: uuid.UUID,
    payload: SummaryUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await set_summary(session, conversation, payload.summary)


@router.post("/{conversation_id}/compress", response_model=ConversationRead)
async def compress_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> ConversationRead:
    """Manually compress the conversation's main thread into a rolling summary.

    Works even when automatic memory would not have summarized yet. Branch
    messages are never touched and Flow chats are skipped; provider failures
    leave the existing summary (and its cutoff) intact instead of raising.
    """
    conversation = await get_owned_conversation(session, user, conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    await force_summarize(request.app.state.db, resolved.provider, settings, conversation_id)
    loaded = await _reload_conversation(session, conversation_id)
    return await read_conversation(session, loaded)


@router.put("/{conversation_id}/tags/{tag_id}", response_model=ConversationRead)
async def put_conversation_tag(
    conversation_id: uuid.UUID,
    tag_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await attach_tag(session, user, conversation, tag_id)


@router.delete("/{conversation_id}/tags/{tag_id}", response_model=ConversationRead)
async def delete_conversation_tag(
    conversation_id: uuid.UUID,
    tag_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await detach_tag(session, conversation, tag_id)


@router.get("/{conversation_id}/messages", response_model=MessageList)
async def get_messages(
    conversation_id: uuid.UUID,
    before_sequence: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageList:
    await get_owned_conversation(session, user, conversation_id)
    return await list_messages(
        session,
        conversation_id,
        before_sequence=before_sequence,
        limit=limit,
    )


class MessageRefineRequest(BaseModel):
    mode: Literal["check", "rewrite"]


class MessageRefineUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_rub: float


class MessageRefineResult(BaseModel):
    message_id: uuid.UUID
    changed: bool
    content: str
    issues: list[str]
    usage: MessageRefineUsage


@router.post(
    "/{conversation_id}/messages/{message_id}/refine",
    response_model=MessageRefineResult,
)
async def refine_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    payload: MessageRefineRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> MessageRefineResult:
    """Check or rewrite a finished assistant answer on the user's click."""
    from datetime import UTC, datetime

    from app.services.answer_refine import refine_answer
    from app.services.errors import NotFoundError
    from app.services.usage_accrual import add_aux_usage

    conversation = await get_owned_conversation(session, user, conversation_id)
    message = await session.get(Message, message_id)
    if (
        message is None
        or message.conversation_id != conversation.id
        or message.role != MessageRole.assistant
    ):
        raise NotFoundError("message not found")
    question = await session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.branch_id == message.branch_id,
            Message.role == MessageRole.user,
            Message.sequence < message.sequence,
        )
        .order_by(Message.sequence.desc())
        .limit(1)
    )
    if question is None:
        raise ValidationError("не найден вопрос к этому ответу")
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    model = (
        (settings.critic_model if settings is not None else "")
        or message.model
        or conversation.model
    )
    outcome = await refine_answer(
        resolved.provider,
        settings,
        model,
        question.content,
        message.content,
        payload.mode,
    )
    if outcome.changed:
        message.content = outcome.content
        parts = list(message.parts or [])
        if parts:
            tool_parts = [
                part for part in parts if isinstance(part, dict) and part.get("type") != "text"
            ]
            message.parts = [*tool_parts, {"type": "text", "text": outcome.content}]
    message.input_tokens = int(message.input_tokens or 0) + outcome.input_tokens
    message.output_tokens = int(message.output_tokens or 0) + outcome.output_tokens
    message.cost_rub = float(message.cost_rub or 0) + outcome.cost_rub
    try:
        add_aux_usage(
            session,
            user,
            kind="answer_refine",
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            cost_rub=outcome.cost_rub,
            conversation_id=conversation.id,
        )
    except Exception:  # noqa: BLE001 - usage accounting must not break the action
        logger.warning("answer_refine_usage_failed", exc_info=True)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()
    return MessageRefineResult(
        message_id=message.id,
        changed=outcome.changed,
        content=outcome.content,
        issues=list(outcome.issues),
        usage=MessageRefineUsage(
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            cost_rub=outcome.cost_rub,
        ),
    )


@router.post("/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: uuid.UUID,
    payload: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> StreamingResponse:
    conversation = await get_owned_conversation(session, user, conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    sanitized_content, secret_findings = mask_secrets(payload.content)
    if secret_findings:
        logger.info(
            "chat_input_secrets_masked",
            extra={"conversation_id": str(conversation_id), "count": len(secret_findings)},
        )
        payload = payload.model_copy(update={"content": sanitized_content})
    # Step 2.7.4: compact before building the request when the standard chat's
    # estimated context is close to the model window (best effort). Flow chats and
    # branches own their own history handling and are skipped here.
    if settings.compaction_auto and conversation.mode != CONVERSATION_MODE_FLOW:
        try:
            estimate = await estimate_conversation_context(session, conversation, settings)
            if should_compact(estimate.used_tokens, estimate.limit_tokens, settings):
                compacted = await compact_conversation(
                    request.app.state.db, resolved.provider, settings, conversation.id
                )
                if compacted:
                    # compact_conversation wrote summary/summary_through_sequence in a
                    # SEPARATE session and committed; with expire_on_commit=False the
                    # request session still holds the stale instance. Force a fresh
                    # read (populate_existing=True) so this same request's
                    # prepare_chat/build_context use the new summary.
                    conversation = await _reload_conversation(session, conversation_id)
        except Exception:
            logger.exception("auto compaction failed for conversation %s", conversation_id)
    prepared = await prepare_chat(
        session,
        settings,
        conversation,
        payload,
        allowed_models=resolved.allowed_models,
        default_model=resolved.default_model,
    )

    async def event_stream():
        async for event in stream_reply(
            session,
            resolved.provider,
            conversation,
            prepared,
            user,
            settings=settings,
            database=request.app.state.db,
            connections=request.app.state.agent_connections,
        ):
            if await request.is_disconnected():
                break
            data = json.dumps(event.data, ensure_ascii=False)
            yield f"event: {event.kind}\ndata: {data}\n\n"

    background = BackgroundTask(
        run_post_chat_tasks,
        request.app.state.db,
        resolved.provider,
        settings,
        conversation.id,
    )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
        background=background,
    )


@router.post("/{conversation_id}/turns", response_model=TurnAccepted, status_code=202)
async def accept_turn(
    conversation_id: uuid.UUID,
    payload: TurnRequest,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TurnAccepted:
    """Accept a message for durable execution (Stage 2.1, opt-in).

    Returns immediately with a queue item; a background executor runs it even if
    the browser closes. The same ``Idempotency-Key`` never creates a second task.
    """
    if not agent_queue.enabled(settings):
        raise NotFoundError("durable turns are disabled")
    conversation = await get_owned_conversation(session, user, conversation_id)
    sanitized_content, secret_findings = mask_secrets(payload.content)
    if secret_findings:
        logger.info(
            "chat_input_secrets_masked",
            extra={"conversation_id": str(conversation_id), "count": len(secret_findings)},
        )
    item, _created = await agent_queue.enqueue_turn(
        session,
        user,
        conversation,
        content=sanitized_content,
        model=payload.model,
        attachment_ids=payload.attachment_ids,
        idempotency_key=(idempotency_key or None),
    )
    position = await agent_queue.queue_position(session, item)
    return TurnAccepted(
        queue_item_id=item.id,
        run_id=item.run_id,
        status=item.status,
        queue_position=position,
    )


@router.get("/{conversation_id}/turns", response_model=list[QueueItemRead])
async def list_turns(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> list[QueueItemRead]:
    if not agent_queue.enabled(settings):
        raise NotFoundError("durable turns are disabled")
    conversation = await get_owned_conversation(session, user, conversation_id)
    items = await agent_queue.list_items(session, user, conversation)
    return [
        QueueItemRead(
            id=item.id,
            conversation_id=item.conversation_id,
            status=item.status,
            mode=item.mode,
            content_preview=item.content[:200],
            run_id=item.run_id,
            attempts=item.attempts,
            error=item.error,
            created_at=item.created_at,
            started_at=item.started_at,
            finished_at=item.finished_at,
        )
        for item in items
    ]


@router.post("/{conversation_id}/turns/{item_id}/cancel", response_model=TurnAccepted)
async def cancel_turn(
    conversation_id: uuid.UUID,
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TurnAccepted:
    if not agent_queue.enabled(settings):
        raise NotFoundError("durable turns are disabled")
    conversation = await get_owned_conversation(session, user, conversation_id)
    cancelled = await agent_queue.cancel_item(session, user, conversation, item_id)
    if not cancelled:
        raise NotFoundError("turn not found or already finished")
    item = await session.get(agent_queue.AgentQueueItem, item_id)
    assert item is not None
    return TurnAccepted(
        queue_item_id=item.id,
        run_id=item.run_id,
        status=item.status,
        queue_position=0,
    )


@router.get("/{conversation_id}/active-run")
async def get_active_run(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """The run this chat is waiting on, for a device without local state (Stage 3)."""
    if not agent_queue.enabled(settings):
        return {"run_id": None, "queue_item_id": None, "status": None, "last_seq": 0}
    conversation = await get_owned_conversation(session, user, conversation_id)
    run = await session.scalar(
        select(AgentRun)
        .where(
            AgentRun.conversation_id == conversation.id,
            AgentRun.status.in_(("queued", "running", "awaiting_confirmation", "awaiting_input")),
        )
        .order_by(AgentRun.created_at.desc())
    )
    if run is None:
        pending = await session.scalar(
            select(AgentQueueItem)
            .where(
                AgentQueueItem.conversation_id == conversation.id,
                AgentQueueItem.status.in_(("queued", "claimed", "running")),
            )
            .order_by(AgentQueueItem.created_at.desc())
        )
        if pending is None:
            return {"run_id": None, "queue_item_id": None, "status": None, "last_seq": 0}
        return {
            "run_id": str(pending.run_id) if pending.run_id else None,
            "queue_item_id": str(pending.id),
            "status": pending.status,
            "last_seq": 0,
        }
    return {
        "run_id": str(run.id),
        "queue_item_id": None,
        "status": run.status,
        "last_seq": run.last_seq,
    }


@router.post("/{conversation_id}/classify-message", response_model=ClassifyMessageRead)
async def classify_message(
    conversation_id: uuid.UUID,
    payload: ClassifyMessageRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> ClassifyMessageRead:
    """Classify a mid-turn message as a continuation (queue) or a new branch.

    Called by the client only while an execution (tool loop) is active. Always
    returns a safe answer: classifier failure means ``continue``.
    """
    from app.services.classifier import classify_incoming

    conversation = await get_owned_conversation(session, user, conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    result = await classify_incoming(
        resolved.provider,
        settings,
        conversation,
        payload.message,
        current_task=payload.current_task or "",
    )
    # The classifier is a real LLM call; charge its tokens/cost like summaries.
    if result.input_tokens or result.output_tokens or result.cost_rub:
        from app.services.usage_accrual import add_aux_usage

        add_aux_usage(
            session,
            user,
            kind="classifier",
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_rub=result.cost_rub,
            conversation_id=conversation.id,
        )
        await session.commit()
    return ClassifyMessageRead(
        intent=result.intent,
        branch_title=result.branch_title,
        confidence=result.confidence,
    )


class PendingToolResolve(BaseModel):
    approve: bool
    arguments: dict | None = None
    remember: Literal["project", "conversation", "turn"] | None = None


def _tool_permission_read(
    row: agent_permissions.ConversationToolPermission | object,
) -> ToolPermissionRead:
    return ToolPermissionRead(
        id=row.id,
        skill_key=row.skill_key,
        resource_pattern=row.resource_pattern,
        decision=row.decision,
        created_at=row.created_at,
        expires_at=getattr(row, "expires_at", None),
        revoked_at=row.revoked_at,
    )


@router.get("/{conversation_id}/permissions", response_model=list[ToolPermissionRead])
async def list_conversation_permissions(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ToolPermissionRead]:
    conversation = await get_owned_conversation(session, user, conversation_id)
    rows = await agent_permissions.list_conversation_permissions(session, conversation.id)
    return [_tool_permission_read(row) for row in rows]


@router.put("/{conversation_id}/permissions", response_model=ToolPermissionRead)
async def set_conversation_permission(
    conversation_id: uuid.UUID,
    payload: ToolPermissionSet,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ToolPermissionRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    if get_skill(payload.skill_key) is None:
        raise ValidationError(f"unknown skill_key: {payload.skill_key}")
    row = await agent_permissions.set_conversation_permission(
        session,
        user,
        conversation.id,
        skill_key=payload.skill_key,
        resource_pattern=payload.resource_pattern,
        decision=payload.decision,
        expires_at=payload.expires_at,
    )
    return _tool_permission_read(row)


@router.delete("/{conversation_id}/permissions", status_code=204)
async def revoke_conversation_permission(
    conversation_id: uuid.UUID,
    skill_key: str = Query(min_length=1, max_length=64),
    resource_pattern: str = Query(default="", max_length=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await get_owned_conversation(session, user, conversation_id)
    await agent_permissions.revoke_conversation_permission(
        session, conversation.id, skill_key=skill_key, resource_pattern=resource_pattern
    )


async def _remember_pending_permission(
    session: AsyncSession,
    user: User,
    conversation,
    pending: PendingTool,
    remember: str,
    settings: Settings,
) -> None:
    if remember == "project":
        project_id = conversation.project_id
        if project_id is None:
            raise ValidationError("conversation is not linked to a project")
        await agent_permissions.set_permission(
            session,
            user,
            project_id,
            skill_key=pending.skill_key,
            resource_pattern="",
            decision="allow",
        )
    elif remember == "conversation":
        await agent_permissions.set_conversation_permission(
            session,
            user,
            conversation.id,
            skill_key=pending.skill_key,
            resource_pattern="",
            decision="allow",
            expires_at=None,
        )
    elif remember == "turn":
        expires_at = datetime.now(UTC) + timedelta(
            minutes=max(1, int(settings.confirm_temp_allow_minutes))
        )
        await agent_permissions.set_conversation_permission(
            session,
            user,
            conversation.id,
            skill_key=pending.skill_key,
            resource_pattern="",
            decision="allow",
            expires_at=expires_at,
        )


async def _append_assistant_message(session: AsyncSession, conversation, text: str) -> None:
    from sqlalchemy import func

    last = (
        await session.scalar(
            select(func.max(Message.sequence)).where(
                Message.conversation_id == conversation.id, Message.branch_id.is_(None)
            )
        )
        or 0
    )
    session.add(
        Message(
            conversation_id=conversation.id,
            sequence=last + 1,
            role=MessageRole.assistant,
            content=text,
            model="tool",
        )
    )
    conversation.updated_at = datetime.now(UTC)


@router.get("/{conversation_id}/pending-tools")
async def list_pending_tools(
    conversation_id: uuid.UUID,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """List confirmation actions for a chat, including stored results.

    Pending/executing/unknown rows let the client restore the dialog after a
    reload; resolved rows let it learn the outcome after a lost HTTP response.
    """
    conversation = await get_owned_conversation(session, user, conversation_id)
    await reconcile_stale(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        settings=settings,
    )
    await session.commit()

    statuses: tuple[str, ...] | None = None
    if status:
        parsed = tuple(part.strip() for part in status.split(",") if part.strip())
        unknown = [item for item in parsed if item not in ALL_STATUSES]
        if unknown:
            raise ValidationError(f"unknown pending-tool status: {', '.join(unknown)}")
        statuses = parsed or None

    rows = await list_actions(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        statuses=statuses,
        limit=min(limit, settings.pending_tool_list_limit),
    )
    return {"items": [action_payload(row) for row in rows]}


@router.get("/{conversation_id}/pending-tools/{pending_id}")
async def get_pending_tool(
    conversation_id: uuid.UUID,
    pending_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Return one action (ownership scoped) so a lost response can be recovered."""
    conversation = await get_owned_conversation(session, user, conversation_id)
    await reconcile_stale(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        settings=settings,
    )
    await session.commit()
    row = await get_action(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        action_id=pending_id,
    )
    if row is None:
        raise NotFoundError("pending tool not found")
    return action_payload(row)


async def _pending_state_response(
    session: AsyncSession,
    pending_id: uuid.UUID,
    *,
    requested_approve: bool,
):
    """Return the stored state after a lost CAS (no second execution)."""
    row = await session.get(PendingTool, pending_id)
    if row is None:
        raise NotFoundError("pending tool not found")
    if row.status == "executing":
        return JSONResponse(status_code=202, content=jsonable_encoder(action_payload(row)))
    conflict = (requested_approve and row.status == "rejected") or (
        not requested_approve and row.status in {"approved", "failed"}
    )
    return action_payload(row, already_resolved=row.status != "pending", conflict=conflict)


async def _waiting_run(session: AsyncSession, user: User, pending_id: uuid.UUID):
    """The run that is waiting on this confirmation, if any (Stage 4.3)."""
    call = await session.scalar(
        select(AgentToolCall).where(AgentToolCall.pending_tool_id == pending_id)
    )
    if call is None or call.run_id is None:
        return None
    run = await agent_journal.get_owned_run(session, user.id, call.run_id)
    if run is None or run.status != "awaiting_confirmation":
        return None
    return run


@router.post("/{conversation_id}/pending-tools/{pending_id}/resolve")
async def resolve_pending_tool(
    conversation_id: uuid.UUID,
    pending_id: uuid.UUID,
    body: PendingToolResolve,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
):
    """Approve or reject a confirmation action, idempotently.

    The first request claims the row atomically and executes it. A lost HTTP
    response may repeat the request safely: the stored state/result is returned
    instead of executing again. ``executing`` returns ``202`` so the client can
    poll. A conflicting decision after completion returns the real state and
    ``conflict=true`` — never a second execution.
    """
    conversation = await get_owned_conversation(session, user, conversation_id)
    await reconcile_stale(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        settings=settings,
    )
    await session.commit()
    pending = await get_action(
        session,
        user_id=user.id,
        conversation_id=conversation.id,
        action_id=pending_id,
    )
    if pending is None:
        raise NotFoundError("pending tool not found")

    if pending.status != "pending":
        return await _pending_state_response(session, pending.id, requested_approve=body.approve)

    # The approval belongs to the stored action only. A UI may echo the same
    # arguments; changing them would attach consent to something the user never
    # saw, so reject it and ask for a fresh confirmation.
    stored = action_arguments(dict(pending.arguments or {}))
    if body.arguments:
        proposed = action_arguments({**stored, **body.arguments})
        if arguments_digest(proposed) != arguments_digest(stored):
            raise ConflictError("arguments changed; confirm the action again")

    if not body.approve:
        rejected = await session.execute(
            update(PendingTool)
            .where(PendingTool.id == pending.id, PendingTool.status == "pending")
            .values(status="rejected", result=REJECTED_RESULT, resolved_at=datetime.now(UTC))
        )
        if rejected.rowcount != 1:
            await session.rollback()
            # A rollback expires ORM instances; use the plain UUID route param
            # instead of ``pending.id`` to avoid a sync lazy-load (MissingGreenlet).
            return await _pending_state_response(session, pending_id, requested_approve=False)
        await session.commit()
        row = await session.get(PendingTool, pending.id)
        if row is None:
            raise NotFoundError("pending tool not found")
        await agent_journal.mark_call_from_pending(
            session, pending.id, status="rejected", error=REJECTED_RESULT
        )
        await session.commit()
        waiting = await _waiting_run(session, user, pending.id)
        if waiting is not None:
            await agent_journal.set_run_status(session, waiting.id, "failed")
        return action_payload(row)

    # Claim the row atomically: a double click, retry or concurrent request
    # must execute the action at most once. `resolved_at` is set with the final
    # status; `started_at` is the stale-execution marker.
    if body.remember == "project" and conversation.project_id is None:
        raise ValidationError("conversation is not linked to a project")
    now = datetime.now(UTC)
    claimed = await session.execute(
        update(PendingTool)
        .where(PendingTool.id == pending.id, PendingTool.status == "pending")
        .values(status="executing", started_at=now)
    )
    if claimed.rowcount != 1:
        await session.rollback()
        # Same reason as the reject branch: ``pending`` is expired after rollback.
        return await _pending_state_response(session, pending_id, requested_approve=True)
    await session.commit()
    pending = await session.get(PendingTool, pending.id)
    if pending is None:
        raise NotFoundError("pending tool not found")
    if body.remember is not None:
        await _remember_pending_permission(
            session, user, conversation, pending, body.remember, settings
        )

    try:
        allowed = {skill.key: skill for skill in _resolve_skills(conversation, settings)}
        approval = ToolApproval.issue(
            user_id=user.id,
            conversation_id=conversation.id,
            skill_key=pending.skill_key,
            arguments=stored,
        )
        call = ToolCall(
            id=f"pending-{pending.id}",
            name=pending.skill_key,
            arguments=json.dumps(stored, ensure_ascii=False),
        )
        outcome = await _execute_tool_call(
            session,
            user,
            conversation,
            allowed,
            call,
            settings=settings,
            connections=request.app.state.agent_connections,
            approval=approval,
        )
    except Exception:
        logger.exception("pending tool %s crashed for conversation %s", pending.id, conversation.id)
        pending.status = "failed"
        pending.result = "Внутренняя ошибка при выполнении действия; результат проверьте вручную."
        pending.resolved_at = datetime.now(UTC)
        await agent_journal.mark_call_from_pending(
            session,
            pending.id,
            status="error",
            error="внутренняя ошибка при выполнении действия",
        )
        await session.commit()
        await _append_assistant_message(session, conversation, pending.result)
        await session.commit()
        return action_payload(pending)

    pending.status = "approved" if outcome.status == "ok" else "failed"
    pending.result = (outcome.summary or "")[:2000]
    pending.detail = (outcome.detail or "")[:4000] or None
    pending.resolved_at = datetime.now(UTC)
    await agent_journal.mark_call_from_pending(
        session,
        pending.id,
        status="ok" if outcome.status == "ok" else "error",
        result=outcome.summary,
        detail=outcome.detail,
        error=None if outcome.status == "ok" else (outcome.summary or "ошибка инструмента"),
    )
    # Persist the decision before the chat note: a note failure must not leave
    # the row stuck in `executing` after the action already ran.
    await session.commit()
    await _append_assistant_message(session, conversation, outcome.summary)
    await session.commit()
    waiting = await _waiting_run(session, user, pending.id)
    if waiting is not None:
        await agent_journal.set_run_status(session, waiting.id, "done")
        if agent_queue.enabled(settings) and agent_journal.enabled(settings):
            await agent_queue.enqueue_turn(
                session,
                user,
                conversation,
                content=(
                    f"[система] Пользователь подтвердил инструмент {pending.skill_key}. "
                    f"Результат: {(outcome.summary or 'выполнено')[:500]}. "
                    "Продолжи выполнение оставшихся шагов и дай итог."
                ),
                idempotency_key=f"resume-{pending.id}",
                branch_id=waiting.branch_id,
            )
    return action_payload(pending)


@router.post("/{conversation_id}/subagents/stream")
async def stream_subagent(
    conversation_id: uuid.UUID,
    payload: SubagentRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> StreamingResponse:
    """Run one role as a subagent; its result is stored in a new branch (3.3/3.4).

    The main thread is never touched: the subagent gets an isolated context and
    writes its user/assistant messages under the branch.
    """
    from app.services.branches import create_branch
    from app.services.role_chain import run_role_chain

    conversation = await get_owned_conversation(session, user, conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    parent_id = payload.parent_message_id
    if parent_id is None:
        parent_id = await session.scalar(
            select(Message.id)
            .where(
                Message.conversation_id == conversation.id,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.desc())
            .limit(1)
        )
    if parent_id is None:
        raise ValidationError("в чате ещё нет сообщений для точки ветвления")
    branch = await create_branch(session, user, conversation, parent_id)
    branch.title = payload.task[:60]
    branch.run_status = "running"
    branch.started_at = datetime.now(UTC)
    await session.commit()

    subagent_run_id = None
    if agent_journal.enabled(settings):
        subagent_run_id = await agent_journal.start_run(
            session,
            conversation,
            user=user,
            kind="subagent",
            model=resolved.default_model or conversation.model,
            branch_id=branch.id,
        )

    async def event_stream():
        final_status = "done"
        try:
            meta = json.dumps(
                {
                    "branch_id": str(branch.id),
                    "run_id": str(subagent_run_id) if subagent_run_id else None,
                },
                ensure_ascii=False,
            )
            yield f"event: meta\ndata: {meta}\n\n"
            async for event in run_role_chain(
                session,
                resolved.provider,
                settings,
                user,
                conversation,
                payload.task,
                [payload.role],
                persist=True,
                branch_id=branch.id,
            ):
                if await request.is_disconnected():
                    final_status = "failed"
                    break
                await agent_journal.append_event(
                    session,
                    subagent_run_id,
                    "role",
                    {
                        "kind": event.kind,
                        "role": event.role,
                        "index": event.index,
                        "total": event.total,
                        "text": (event.text or "")[:1000],
                        "error": event.error,
                        "message_id": str(event.message_id) if event.message_id else None,
                    },
                )
                data = json.dumps(
                    {
                        "role": event.role,
                        "index": event.index,
                        "total": event.total,
                        "text": event.text,
                        "error": event.error,
                        "message_id": event.message_id,
                    },
                    ensure_ascii=False,
                )
                yield f"event: {event.kind}\ndata: {data}\n\n"
        finally:
            branch.run_status = final_status
            branch.finished_at = datetime.now(UTC)
            await agent_journal.finish_run(
                session,
                subagent_run_id,
                status="done" if final_status == "done" else "failed",
            )
            await session.commit()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{conversation_id}/chain/stream")
async def stream_role_chain(
    conversation_id: uuid.UUID,
    payload: ChainRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> StreamingResponse:
    """Run a task through a chain of roles with isolated contexts (SSE).

    Each role (curator/documentalist/reviewer/...) receives only the original
    task plus the previous role's result, so the roles do not share context.
    """
    from app.services.role_chain import run_role_chain

    conversation = await get_owned_conversation(session, user, conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)

    async def event_stream():
        async for event in run_role_chain(
            session,
            resolved.provider,
            settings,
            user,
            conversation,
            payload.task,
            payload.roles,
        ):
            if await request.is_disconnected():
                break
            data = json.dumps(
                {
                    "role": event.role,
                    "index": event.index,
                    "total": event.total,
                    "text": event.text,
                    "error": event.error,
                    "message_id": event.message_id,
                },
                ensure_ascii=False,
            )
            yield f"event: {event.kind}\ndata: {data}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
