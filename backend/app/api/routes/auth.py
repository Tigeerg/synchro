from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    client_ip,
    get_app_settings,
    get_current_user,
    get_rate_limiter,
    get_session,
)
from app.core.config import Settings
from app.core.rate_limit import (
    SCOPE_LOGIN,
    SCOPE_REFRESH,
    SCOPE_REGISTER,
    InMemoryRateLimiter,
    rate_limit_key,
)
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    LocaleUpdate,
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdate,
    RefreshRequest,
    RegisterRequest,
    TokenPairRead,
    UserRead,
)
from app.services.auth import (
    change_password,
    login_user,
    logout_user,
    refresh_tokens,
    register_user,
    update_user_locale,
    update_user_profile,
    user_to_read,
)
from app.services.errors import RateLimitError

router = APIRouter(prefix="/auth", tags=["auth"])


def rate_limit_or_raise(limiter: InMemoryRateLimiter, key: str) -> None:
    allowed, retry_after = limiter.check(key)
    if not allowed:
        raise RateLimitError(retry_after)


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_rate_limiter),
) -> AuthResponse:
    rate_limit_or_raise(limiter, rate_limit_key(SCOPE_REGISTER, client_ip(request)))
    user, tokens = await register_user(session, settings, payload)
    return AuthResponse(user=user_to_read(user), tokens=tokens)


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_rate_limiter),
) -> AuthResponse:
    key = rate_limit_key(SCOPE_LOGIN, client_ip(request), payload.email)
    rate_limit_or_raise(limiter, key)
    user, tokens = await login_user(session, settings, payload.email, payload.password)
    # A successful login clears the budget, so a wrong-password burst cannot keep
    # the legitimate owner locked out after they type the password correctly.
    limiter.reset(key)
    return AuthResponse(user=user_to_read(user), tokens=tokens)


@router.post("/refresh", response_model=TokenPairRead)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    limiter: InMemoryRateLimiter = Depends(get_rate_limiter),
) -> TokenPairRead:
    rate_limit_or_raise(limiter, rate_limit_key(SCOPE_REFRESH, client_ip(request)))
    return await refresh_tokens(session, settings, payload.refresh_token)


@router.post("/password", response_model=TokenPairRead)
async def password(
    payload: PasswordChangeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TokenPairRead:
    return await change_password(
        session, settings, user, payload.current_password, payload.new_password
    )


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


@router.patch("/profile", response_model=UserRead)
async def update_profile(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    updated = await update_user_profile(session, user, payload)
    return user_to_read(updated)
