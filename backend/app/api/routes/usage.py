from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.chat import UsageRead
from app.services.usage import usage_summary

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("/summary", response_model=UsageRead)
async def get_usage_summary(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UsageRead:
    return await usage_summary(session, user)
