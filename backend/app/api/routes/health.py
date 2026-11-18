from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.services.health_status import health_payload, resolve_provider_source

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/db")
async def health_db(session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("")
async def health(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    provider, source = await resolve_provider_source(session, request.app.state.settings)
    return health_payload(request.app.state.settings, provider=provider, provider_source=source)
