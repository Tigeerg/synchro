from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.chat import ConversationRead
from app.schemas.flow import FlowNoteList, FlowNoteRead, PromoteRequest
from app.services.conversations import get_owned_conversation, read_conversation
from app.services.flow import (
    delete_note,
    get_or_create_flow,
    list_notes,
    promote_flow,
    reset_flow,
)

router = APIRouter(tags=["flow"])


@router.get("/flow", response_model=ConversationRead)
async def get_flow(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ConversationRead:
    conversation = await get_or_create_flow(session, settings, user)
    return await read_conversation(session, conversation)


@router.post("/flow/reset", response_model=ConversationRead)
async def post_flow_reset(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ConversationRead:
    conversation = await get_or_create_flow(session, settings, user)
    await reset_flow(session, conversation)
    return await read_conversation(session, conversation)


@router.get("/conversations/{conversation_id}/flow-notes", response_model=FlowNoteList)
async def get_flow_notes(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FlowNoteList:
    notes = await list_notes(session, user, conversation_id)
    return FlowNoteList(items=[FlowNoteRead.model_validate(note) for note in notes])


@router.delete("/flow-notes/{note_id}", status_code=204)
async def remove_flow_note(
    note_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_note(session, user, note_id)


@router.post(
    "/conversations/{conversation_id}/promote",
    response_model=ConversationRead,
    status_code=201,
)
async def post_promote(
    conversation_id: uuid.UUID,
    payload: PromoteRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ConversationRead:
    conversation = await get_owned_conversation(session, user, conversation_id)
    return await promote_flow(session, settings, user, conversation, payload)
