from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    LocaleUpdate,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairRead,
    UserRead,
)
from app.services.auth import (
    login_user,
    logout_user,
    refresh_tokens,
    register_user,
    update_user_locale,
    user_to_read,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    user, tokens = await register_user(session, settings, payload)
    return AuthResponse(user=user_to_read(user), tokens=tokens)


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthResponse:
    user, tokens = await login_user(session, settings, payload.email, payload.password)
    return AuthResponse(user=user_to_read(user), tokens=tokens)


@router.post("/refresh", response_model=TokenPairRead)
async def refresh(
    payload: RefreshRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TokenPairRead:
    return await refresh_tokens(session, settings, payload.refresh_token)


@router.post("/logout", status_code=204)
async def logout(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await logout_user(session, user)


@router.get("/me", response_model=UserRead)
async def me(user: User = Depends(get_current_user)) -> UserRead:
    return user_to_read(user)


@router.patch("/me/preferences", response_model=UserRead)
async def update_preferences(
    payload: LocaleUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    updated = await update_user_locale(session, user, payload.locale)
    return user_to_read(updated)
