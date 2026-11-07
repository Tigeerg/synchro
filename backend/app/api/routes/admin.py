from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_owner_user, get_session
from app.models.user import User
from app.schemas.analytics import AnalyticsResponse
from app.services.analytics import get_analytics

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/analytics", response_model=AnalyticsResponse)
async def get_admin_analytics(
    days: int = Query(30, ge=1, le=365),
    user: User = Depends(get_owner_user),
    session: AsyncSession = Depends(get_session),
) -> AnalyticsResponse:
    return await get_analytics(session, days)
