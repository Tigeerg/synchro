from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.capabilities import CapabilityList
from app.services.capabilities import resolve_capabilities

router = APIRouter(tags=["capabilities"])


@router.get("/capabilities", response_model=CapabilityList)
async def get_capabilities(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    user: User = Depends(get_current_user),
) -> CapabilityList:
    """What the account can do right now and by which executor (server/cloud/device)."""
    connections = request.app.state.agent_connections
    items = await resolve_capabilities(session, user, settings, connections)
    return CapabilityList(items=items)
