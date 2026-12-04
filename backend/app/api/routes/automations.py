from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.automation import (
    ScheduledPromptCreate,
    ScheduledPromptRead,
    ScheduledPromptUpdate,
)
from app.services import automations
from app.services.conversations import get_owned_conversation
from app.services.errors import NotFoundError

router = APIRouter(prefix="", tags=["automations"])


def _require_enabled(settings: Settings) -> None:
    if not automations.enabled(settings):
        raise NotFoundError("automations are disabled")


@router.get("/automations", response_model=list[ScheduledPromptRead])
async def list_all_automations(
    conversation_id: uuid.UUID | None = Query(None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> list[ScheduledPromptRead]:
    _require_enabled(settings)
    rows = await automations.list_prompts(session, user, conversation_id=conversation_id)
    return [ScheduledPromptRead.model_validate(row) for row in rows]


@router.get(
    "/conversations/{conversation_id}/automations",
    response_model=list[ScheduledPromptRead],
)
async def list_conversation_automations(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> list[ScheduledPromptRead]:
    _require_enabled(settings)
    conversation = await get_owned_conversation(session, user, conversation_id)
    rows = await automations.list_prompts(session, user, conversation_id=conversation.id)
    return [ScheduledPromptRead.model_validate(row) for row in rows]


@router.post(
    "/conversations/{conversation_id}/automations",
    response_model=ScheduledPromptRead,
    status_code=201,
)
async def create_automation(
    conversation_id: uuid.UUID,
    payload: ScheduledPromptCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ScheduledPromptRead:
    _require_enabled(settings)
    conversation = await get_owned_conversation(session, user, conversation_id)
    row = await automations.create_prompt(
        session,
        user,
        conversation,
        title=payload.title,
        content=payload.content,
        run_at=payload.run_at,
        interval_seconds=payload.interval_seconds,
        model=payload.model,
    )
    return ScheduledPromptRead.model_validate(row)


@router.patch("/automations/{prompt_id}", response_model=ScheduledPromptRead)
async def patch_automation(
    prompt_id: uuid.UUID,
    payload: ScheduledPromptUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ScheduledPromptRead:
    _require_enabled(settings)
    row = await automations.update_prompt(
        session,
        user,
        prompt_id,
        title=payload.title,
        content=payload.content,
        enabled=payload.enabled,
        run_at=payload.run_at,
        interval_seconds=payload.interval_seconds,
        clear_interval=payload.clear_interval,
    )
    return ScheduledPromptRead.model_validate(row)


@router.delete("/automations/{prompt_id}", status_code=204)
async def delete_automation(
    prompt_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    _require_enabled(settings)
    await automations.delete_prompt(session, user, prompt_id)
