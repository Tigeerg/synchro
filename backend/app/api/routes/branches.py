from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.deps import get_app_settings, get_current_user, get_provider, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.branch import BranchCreate, BranchList, BranchMergeRequest, BranchRead
from app.schemas.chat import ChatRequest, MessageList, MessageRead, TurnAccepted, TurnRequest
from app.services import agent_queue
from app.services.ai.base import ChatProvider
from app.services.branches import (
    _to_read,
    create_branch,
    delete_branch,
    get_owned_branch,
    list_branch_messages,
    list_branches,
    merge_branch,
)
from app.services.chat import prepare_chat, stream_reply
from app.services.conversations import get_owned_conversation
from app.services.errors import NotFoundError
from app.services.flow import run_post_chat_tasks
from app.services.provider_resolution import resolve_conversation_provider
from app.services.secret_guard import mask_secrets

router = APIRouter(prefix="", tags=["branches"])
logger = logging.getLogger(__name__)


@router.get("/conversations/{conversation_id}/branches", response_model=BranchList)
async def get_branches(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BranchList:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await list_branches(session, user, conversation)


@router.post(
    "/conversations/{conversation_id}/branches",
    response_model=BranchRead,
    status_code=201,
)
async def post_branch(
    conversation_id: uuid.UUID,
    payload: BranchCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BranchRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    branch = await create_branch(session, user, conversation, payload.parent_message_id)
    return _to_read(branch, 0)


@router.delete("/branches/{branch_id}", status_code=204)
async def remove_branch(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    branch = await get_owned_branch(session, user, branch_id)
    await delete_branch(session, user, branch)


@router.get("/branches/{branch_id}/messages", response_model=MessageList)
async def get_branch_messages(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageList:
    branch = await get_owned_branch(session, user, branch_id)
    return await list_branch_messages(session, user, branch)


@router.post("/branches/{branch_id}/cancel", status_code=204)
async def cancel_branch(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Mark a running branch as cancelled (3.3 B2).

    The client aborts its own SSE request; this keeps the stored state honest so
    indicators elsewhere stop showing "running".
    """
    branch = await get_owned_branch(session, user, branch_id)
    if branch.run_status == "running":
        branch.run_status = "failed"
        branch.finished_at = datetime.now(UTC)
        await session.commit()


@router.post("/branches/{branch_id}/merge", response_model=MessageRead)
async def merge_branch_message(
    branch_id: uuid.UUID,
    payload: BranchMergeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageRead:
    branch = await get_owned_branch(session, user, branch_id)
    message = await merge_branch(session, user, branch, payload.content)
    return MessageRead.model_validate(message)


@router.post("/branches/{branch_id}/messages/stream")
async def stream_branch_message(
    branch_id: uuid.UUID,
    payload: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    provider: ChatProvider = Depends(get_provider),
) -> StreamingResponse:
    branch = await get_owned_branch(session, user, branch_id)
    conversation = await get_owned_conversation(session, user, branch.conversation_id)
    resolved = await resolve_conversation_provider(session, settings, conversation, provider)
    sanitized_content, secret_findings = mask_secrets(payload.content)
    if secret_findings:
        logger.info(
            "chat_input_secrets_masked",
            extra={"conversation_id": str(conversation.id), "count": len(secret_findings)},
        )
        payload = payload.model_copy(update={"content": sanitized_content})
    prepared = await prepare_chat(
        session,
        settings,
        conversation,
        payload,
        allowed_models=resolved.allowed_models,
        default_model=resolved.default_model,
        branch=branch,
    )
    # Mark the branch as running so other tabs/indicators can show it (3.3 B2).
    branch.run_status = "running"
    branch.started_at = datetime.now(UTC)
    branch.finished_at = None
    await session.commit()

    async def event_stream():
        final_status = "done"
        try:
            async for event in stream_reply(
                session,
                resolved.provider,
                conversation,
                prepared,
                user,
                branch=branch,
                settings=settings,
                database=request.app.state.db,
                connections=request.app.state.agent_connections,
            ):
                if await request.is_disconnected():
                    final_status = "failed"
                    break
                data = json.dumps(event.data, ensure_ascii=False)
                yield f"event: {event.kind}\ndata: {data}\n\n"
        except Exception:
            final_status = "failed"
            raise
        finally:
            branch.run_status = final_status
            branch.finished_at = datetime.now(UTC)
            await session.commit()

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


@router.post("/branches/{branch_id}/turns", response_model=TurnAccepted, status_code=202)
async def accept_branch_turn(
    branch_id: uuid.UUID,
    payload: TurnRequest,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)] = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TurnAccepted:
    """Accept a branch message for durable execution (Stage 3).

    The turn runs in the branch context even if the browser closes; the same
    ``Idempotency-Key`` never creates a second task.
    """
    if not agent_queue.enabled(settings):
        raise NotFoundError("durable turns are disabled")
    branch = await get_owned_branch(session, user, branch_id)
    conversation = await get_owned_conversation(session, user, branch.conversation_id)
    sanitized_content, secret_findings = mask_secrets(payload.content)
    if secret_findings:
        logger.info(
            "chat_input_secrets_masked",
            extra={"conversation_id": str(conversation.id), "count": len(secret_findings)},
        )
    item, _created = await agent_queue.enqueue_turn(
        session,
        user,
        conversation,
        content=sanitized_content,
        model=payload.model,
        attachment_ids=payload.attachment_ids,
        idempotency_key=(idempotency_key or None),
        branch_id=branch.id,
    )
    position = await agent_queue.queue_position(session, item)
    return TurnAccepted(
        queue_item_id=item.id,
        run_id=item.run_id,
        status=item.status,
        queue_position=position,
    )
