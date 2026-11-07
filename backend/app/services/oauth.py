from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import create_token_pair
from app.models.oauth_account import UserOAuthAccount
from app.models.user import RefreshSession, User
from app.services.errors import NotFoundError

OAUTH_MODE = Literal["login", "link"]
OAUTH_STATE_LIFETIME = timedelta(minutes=10)
OAUTH_REQUEST_TIMEOUT = 10.0

# Stable redirect reasons exposed to the frontend fragment (never internal details).
REASON_INVALID_STATE = "invalid_state"
REASON_NOT_CONFIGURED = "provider_not_configured"
REASON_PROVIDER_ERROR = "provider_error"
REASON_NOT_LINKED = "not_linked"
REASON_CONFLICT = "conflict"


class OAuthFlowError(Exception):
    """An OAuth flow failure that maps to a 302 to the frontend."""

    def __init__(self, reason: str, *, route: str = "login") -> None:
        super().__init__(reason)
        self.reason = reason
        # Where to send the user on error: the login page or settings.
        self.route = route


@dataclass(frozen=True)
class OAuthProviderSpec:
    key: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    scope: str


PROVIDERS: dict[str, OAuthProviderSpec] = {
    "yandex": OAuthProviderSpec(
        key="yandex",
        authorize_url="https://oauth.yandex.ru/authorize",
        token_url="https://oauth.yandex.ru/token",
        userinfo_url="https://login.yandex.ru/info?format=json",
        scope="login:email login:info",
    ),
    "mailru": OAuthProviderSpec(
        key="mailru",
        authorize_url="https://oauth.mail.ru/login",
        token_url="https://oauth.mail.ru/token",
        userinfo_url="https://oauth.mail.ru/userinfo",
        scope="userinfo",
    ),
    "google": OAuthProviderSpec(
        key="google",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
        scope="openid email profile",
    ),
}


def provider_enabled(settings: Settings, provider: str) -> bool:
    if provider not in PROVIDERS:
        return False
    return bool(settings.oauth_client_id(provider)) and bool(
        settings.oauth_client_secret_value(provider)
    )


def providers_status(settings: Settings) -> list[dict[str, object]]:
    return [{"provider": key, "enabled": provider_enabled(settings, key)} for key in PROVIDERS]


def _redirect_uri(settings: Settings, provider: str) -> str:
    base = settings.public_base_url.strip().rstrip("/")
    return f"{base}/api/v1/auth/oauth/{provider}/callback"


def _frontend_url(settings: Settings, path: str) -> str:
    base = (settings.frontend_base_url or settings.public_base_url).strip().rstrip("/")
    return f"{base}{path}"


def _code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _sign_state(
    settings: Settings,
    *,
    provider: str,
    mode: OAUTH_MODE,
    code_verifier: str,
    user_id: uuid.UUID | None,
) -> str:
    now = datetime.now(UTC)
    payload = {
        "type": "oauth_state",
        "provider": provider,
        "mode": mode,
        "user_id": str(user_id) if user_id else None,
        "nonce": secrets.token_urlsafe(16),
        "cv": code_verifier,
        "iat": now,
        "exp": now + OAUTH_STATE_LIFETIME,
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def _decode_state(settings: Settings, token: str) -> dict[str, object]:
    try:
        payload: dict[str, object] = jwt.decode(
            token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"]
        )
    except jwt.PyJWTError:
        raise OAuthFlowError(REASON_INVALID_STATE) from None
    if payload.get("type") != "oauth_state":
        raise OAuthFlowError(REASON_INVALID_STATE)
    return payload


def start_oauth_url(
    settings: Settings,
    provider: str,
    mode: OAUTH_MODE,
    *,
    user_id: uuid.UUID | None = None,
) -> str:
    if provider not in PROVIDERS:
        raise NotFoundError("oauth provider is not configured")
    spec = PROVIDERS[provider]
    if not provider_enabled(settings, provider):
        raise NotFoundError("oauth provider is not configured")

    code_verifier = secrets.token_urlsafe(64)
    params = {
        "client_id": settings.oauth_client_id(provider),
        "redirect_uri": _redirect_uri(settings, provider),
        "response_type": "code",
        "scope": spec.scope,
        "state": _sign_state(
            settings, provider=provider, mode=mode, code_verifier=code_verifier, user_id=user_id
        ),
        "code_challenge": _code_challenge(code_verifier),
        "code_challenge_method": "S256",
    }
    return f"{spec.authorize_url}?{urlencode(params)}"


async def _exchange_code(
    spec: OAuthProviderSpec,
    settings: Settings,
    *,
    provider: str,
    code: str,
    code_verifier: str,
    transport: httpx.AsyncBaseTransport | None,
) -> str:
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _redirect_uri(settings, provider),
        "client_id": settings.oauth_client_id(provider),
        "client_secret": settings.oauth_client_secret_value(provider),
        "code_verifier": code_verifier,
    }
    try:
        async with httpx.AsyncClient(transport=transport, timeout=OAUTH_REQUEST_TIMEOUT) as client:
            response = await client.post(spec.token_url, data=payload)
    except httpx.HTTPError:
        raise OAuthFlowError(REASON_PROVIDER_ERROR) from None
    if response.status_code != 200:
        raise OAuthFlowError(REASON_PROVIDER_ERROR)
    try:
        token = str(response.json()["access_token"])
    except (ValueError, KeyError):
        raise OAuthFlowError(REASON_PROVIDER_ERROR) from None
    return token


async def _fetch_userinfo(
    spec: OAuthProviderSpec, access_token: str, transport: httpx.AsyncBaseTransport | None
) -> dict[str, object]:
    try:
        async with httpx.AsyncClient(transport=transport, timeout=OAUTH_REQUEST_TIMEOUT) as client:
            response = await client.get(
                spec.userinfo_url, headers={"Authorization": f"Bearer {access_token}"}
            )
    except httpx.HTTPError:
        raise OAuthFlowError(REASON_PROVIDER_ERROR) from None
    if response.status_code != 200:
        raise OAuthFlowError(REASON_PROVIDER_ERROR)
    try:
        return dict(response.json())
    except ValueError:
        raise OAuthFlowError(REASON_PROVIDER_ERROR) from None


def _normalize_profile(
    provider: str, data: dict[str, object]
) -> tuple[str, str | None, str | None]:
    if provider == "yandex":
        provider_user_id = str(data.get("id") or "")
        email = data.get("default_email") or data.get("email")
        display_name = data.get("real_name") or data.get("display_name") or data.get("login")
    elif provider == "mailru":
        provider_user_id = str(data.get("id") or "")
        email = data.get("email")
        display_name = data.get("name") or data.get("nickname")
    else:  # google
        provider_user_id = str(data.get("sub") or "")
        email = data.get("email")
        display_name = data.get("name")
    if not provider_user_id:
        raise OAuthFlowError(REASON_PROVIDER_ERROR)
    return (
        provider_user_id,
        str(email) if email else None,
        str(display_name) if display_name else None,
    )


def _issue_pair(session: AsyncSession, user: User, settings: Settings):
    pair = create_token_pair(user.id, user.refresh_version, settings)
    session.add(
        RefreshSession(
            user_id=user.id,
            jti=pair.refresh_jti,
            expires_at=pair.refresh_expires_at,
            created_at=datetime.now(UTC),
        )
    )
    return pair


async def handle_oauth_callback(
    session: AsyncSession,
    settings: Settings,
    *,
    provider: str,
    code: str,
    state_token: str,
    transport: httpx.AsyncBaseTransport | None,
) -> str:
    """Complete an OAuth flow and return the frontend redirect URL as a string."""
    if provider not in PROVIDERS or not provider_enabled(settings, provider):
        raise OAuthFlowError(REASON_NOT_CONFIGURED)

    try:
        payload = _decode_state(settings, state_token)
    except OAuthFlowError:
        raise
    if payload.get("provider") != provider or payload.get("mode") not in ("login", "link"):
        raise OAuthFlowError(REASON_INVALID_STATE)
    mode = str(payload["mode"])
    code_verifier = str(payload.get("cv") or "")
    if not code or not code_verifier:
        raise OAuthFlowError(REASON_INVALID_STATE)

    if mode == "link":
        try:
            user_id = uuid.UUID(str(payload["user_id"]))
        except (KeyError, ValueError):
            raise OAuthFlowError(REASON_INVALID_STATE) from None

    spec = PROVIDERS[provider]
    access_token = await _exchange_code(
        spec,
        settings,
        provider=provider,
        code=code,
        code_verifier=code_verifier,
        transport=transport,
    )
    profile = await _fetch_userinfo(spec, access_token, transport)
    provider_user_id, email, display_name = _normalize_profile(provider, profile)

    existing = await session.scalar(
        select(UserOAuthAccount).where(
            UserOAuthAccount.provider == provider,
            UserOAuthAccount.provider_user_id == provider_user_id,
        )
    )

    if mode == "login":
        if existing is None:
            return _frontend_url(settings, "/login#oauth=not_linked")
        user = await session.get(User, existing.user_id)
        if user is None or not user.is_active:
            raise OAuthFlowError(REASON_PROVIDER_ERROR)
        pair = _issue_pair(session, user, settings)
        await session.commit()
        return _frontend_url(
            settings,
            f"/login#oauth=ok&access={pair.access_token}&refresh={pair.refresh_token}",
        )

    # mode == "link"
    if existing is not None:
        if existing.user_id != user_id:
            raise OAuthFlowError(REASON_CONFLICT, route="settings")
        return _frontend_url(settings, "/settings#oauth=linked")

    session.add(
        UserOAuthAccount(
            user_id=user_id,
            provider=provider,
            provider_user_id=provider_user_id,
            email=email,
            display_name=display_name,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise OAuthFlowError(REASON_CONFLICT, route="settings") from None
    return _frontend_url(settings, "/settings#oauth=linked")


async def list_links(session: AsyncSession, user_id: uuid.UUID) -> list[UserOAuthAccount]:
    rows = await session.scalars(
        select(UserOAuthAccount)
        .where(UserOAuthAccount.user_id == user_id)
        .order_by(UserOAuthAccount.provider)
    )
    return list(rows.all())


async def unlink_provider(session: AsyncSession, user_id: uuid.UUID, provider: str) -> None:
    if provider not in PROVIDERS:
        raise NotFoundError("oauth provider is not configured")
    row = await session.scalar(
        select(UserOAuthAccount).where(
            UserOAuthAccount.user_id == user_id, UserOAuthAccount.provider == provider
        )
    )
    if row is None:
        raise NotFoundError("oauth account is not linked")
    await session.delete(row)
    await session.commit()
