from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.skills import ToolRunList
from app.services.conversations import get_owned_conversation
from app.services.tool_runs import list_tool_runs

router = APIRouter(prefix="/conversations", tags=["tool-runs"])


@router.get("/{conversation_id}/tool-runs", response_model=ToolRunList)
async def get_tool_runs(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ToolRunList:
    await get_owned_conversation(session, user, conversation_id)
    return await list_tool_runs(session, conversation_id, user.id, limit=limit, offset=offset)
