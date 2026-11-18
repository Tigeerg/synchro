from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.rate_limit import InMemoryRateLimiter
from app.core.security import decode_token
from app.models.user import User
from app.services.ai.base import ChatProvider
from app.services.errors import AuthenticationError, ForbiddenError

bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> InMemoryRateLimiter:
    return request.app.state.rate_limiter


def get_doc_rate_limiter(request: Request) -> InMemoryRateLimiter:
    """Separate budget for document viewer endpoints (P1.1)."""
    return request.app.state.doc_rate_limiter


def client_ip(request: Request) -> str:
    """Real client address for rate limiting.

    Uses `request.client.host`, deliberately not the X-Forwarded-For header: uvicorn
    is started with `--proxy-headers --forwarded-allow-ips='*'` (see docker-entrypoint.sh),
    so it already rewrites `client` to the forwarded IP for requests that come from a
    trusted proxy. Reading the raw header here would let a direct attacker spoof the IP,
    so a spoofable value is never used.
    """
    return request.client.host if request.client is not None else ""


def get_provider(request: Request) -> ChatProvider:
    return request.app.state.provider


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.session_factory() as session:
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("authentication required")
    try:
        claims = decode_token(credentials.credentials, settings, "access")
    except ValueError as exc:
        raise AuthenticationError("invalid access token") from exc

    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("invalid access token")
    if user.refresh_version != claims.refresh_version:
        raise AuthenticationError("access token has been revoked")
    return user


async def get_owner_user(user: User = Depends(get_current_user)) -> User:
    if not user.is_owner:
        raise ForbiddenError("owner access required")
    return user


def parse_uuid(value: str, field: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        from app.services.errors import NotFoundError

        raise NotFoundError(f"{field} not found") from exc


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> User | None:
    """Return the authenticated user or None when no valid token is supplied.

    Used by endpoints that behave differently based on whether the caller is
    signed in (e.g. OAuth link mode which requires a token).
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    try:
        claims = decode_token(credentials.credentials, settings, "access")
    except ValueError:
        return None
    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        return None
    if user.refresh_version != claims.refresh_version:
        return None
    return user
