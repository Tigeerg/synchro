from __future__ import annotations

import secrets
import string
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import (
    TokenPair,
    create_token_pair,
    decode_token,
    hash_password,
    new_refresh_version,
    verify_password,
)
from app.models.user import RefreshSession, User
from app.schemas.auth import (
    ProfileUpdate,
    RegisterRequest,
    SupportedLocale,
    TokenPairRead,
    UserRead,
)
from app.services.errors import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from app.services.provider_profiles import find_profile

# Revoked refresh sessions older than this are purged on each successful login.
REVOKED_SESSION_RETENTION_DAYS = 30


def token_pair_to_read(pair: TokenPair) -> TokenPairRead:
    return TokenPairRead(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        token_type="bearer",
        expires_in=pair.expires_in,
    )


async def _issue_tokens(session: AsyncSession, user: User, settings: Settings) -> TokenPairRead:
    pair = create_token_pair(user.id, user.refresh_version, settings)
    session.add(
        RefreshSession(
            user_id=user.id,
            jti=pair.refresh_jti,
            expires_at=pair.refresh_expires_at,
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return token_pair_to_read(pair)


async def register_user(
    session: AsyncSession, settings: Settings, payload: RegisterRequest
) -> tuple[User, TokenPairRead]:
    user_count = await session.scalar(select(func.count(User.id))) or 0
    if user_count > 0 and not settings.allow_registration:
        raise ForbiddenError("registration is closed")

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip() or "Owner",
        locale=payload.locale,
        is_owner=user_count == 0,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing = await session.scalar(select(User).where(User.email == payload.email))
        if existing is not None:
            raise ConflictError("an account with this email already exists") from exc
        raise ConflictError("the owner account is already registered") from exc

    await session.refresh(user)
    tokens = await _issue_tokens(session, user, settings)
    return user, tokens


async def login_user(
    session: AsyncSession, settings: Settings, email: str, password: str
) -> tuple[User, TokenPairRead]:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.password_hash):
        raise AuthenticationError("invalid email or password")
    if not user.is_active:
        raise ForbiddenError("account is disabled")

    await cleanup_expired_sessions(session, user.id)
    tokens = await _issue_tokens(session, user, settings)
    return user, tokens


async def refresh_tokens(
    session: AsyncSession, settings: Settings, refresh_token: str
) -> TokenPairRead:
    try:
        claims = decode_token(refresh_token, settings, "refresh")
    except ValueError as exc:
        raise AuthenticationError("invalid refresh token") from exc

    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("invalid refresh token")
    if user.refresh_version != claims.refresh_version:
        raise AuthenticationError("refresh token has been revoked")

    stored = await session.scalar(
        select(RefreshSession).where(
            RefreshSession.jti == claims.jti,
            RefreshSession.user_id == user.id,
        )
    )
    if stored is None:
        raise AuthenticationError("invalid refresh token")

    if stored.revoked_at is not None:
        await _reject_replayed_token(session, user)
        raise AuthenticationError("refresh token has been revoked")

    if _is_expired(stored.expires_at):
        stored.revoked_at = datetime.now(UTC)
        await session.commit()
        raise AuthenticationError("refresh token has expired")

    pair = create_token_pair(user.id, user.refresh_version, settings)
    now = datetime.now(UTC)
    claimed = await session.scalar(
        update(RefreshSession)
        .where(
            RefreshSession.id == stored.id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now, replaced_by_jti=pair.refresh_jti)
        .returning(RefreshSession.id)
    )
    if claimed is None:
        # Another request won the atomic claim. Re-read to distinguish replay from expiry.
        current = await session.scalar(
            select(RefreshSession)
            .where(
                RefreshSession.jti == claims.jti,
                RefreshSession.user_id == user.id,
            )
            .execution_options(populate_existing=True)
        )
        if current is not None and current.revoked_at is not None:
            await _reject_replayed_token(session, user)
            raise AuthenticationError("refresh token has been revoked")
        raise AuthenticationError("invalid refresh token")

    session.add(
        RefreshSession(
            user_id=user.id,
            jti=pair.refresh_jti,
            expires_at=pair.refresh_expires_at,
            created_at=now,
        )
    )
    await session.commit()
    return token_pair_to_read(pair)


async def _reject_replayed_token(session: AsyncSession, user: User) -> None:
    # A revoked token was replayed: assume theft and revoke every session.
    user.refresh_version = new_refresh_version(user.refresh_version)
    await _revoke_all_sessions(session, user)
    await session.commit()


async def logout_user(session: AsyncSession, user: User) -> None:
    user.refresh_version = new_refresh_version(user.refresh_version)
    await _revoke_all_sessions(session, user)
    await session.commit()


async def _revoke_all_sessions(session: AsyncSession, user: User) -> None:
    await session.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user.id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )


async def cleanup_expired_sessions(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Purge stale refresh sessions so the table does not grow unbounded.

    Removes every session of the user that is already expired together with
    revoked sessions older than the retention window. Active (unexpired,
    unrevoked) sessions are kept.
    """
    now = datetime.now(UTC)
    revoked_cutoff = now - timedelta(days=REVOKED_SESSION_RETENTION_DAYS)
    await session.execute(
        delete(RefreshSession).where(
            RefreshSession.user_id == user_id,
            or_(
                RefreshSession.expires_at < now,
                RefreshSession.revoked_at < revoked_cutoff,
            ),
        )
    )


async def change_password(
    session: AsyncSession,
    settings: Settings,
    user: User,
    current_password: str,
    new_password: str,
) -> TokenPairRead:
    """Verify the current password, update the hash and revoke every session.

    Revoking all sessions (including the one that authenticated this request)
    logs every other device out; fresh tokens are issued in the response so the
    caller is not dropped.
    """
    if not verify_password(current_password, user.password_hash):
        raise AuthenticationError("current password is incorrect")

    user.password_hash = hash_password(new_password)
    user.refresh_version = new_refresh_version(user.refresh_version)
    await _revoke_all_sessions(session, user)

    pair = create_token_pair(user.id, user.refresh_version, settings)
    session.add(
        RefreshSession(
            user_id=user.id,
            jti=pair.refresh_jti,
            expires_at=pair.refresh_expires_at,
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return token_pair_to_read(pair)


def _generate_password(length: int = 16) -> str:
    """Cryptographically random password from letters, digits and symbols."""
    alphabet = string.ascii_letters + string.digits + string.punctuation
    return "".join(secrets.choice(alphabet) for _ in range(length))


async def reset_user_password(
    session: AsyncSession, user: User, new_password: str | None
) -> tuple[str, str]:
    """Set a user's password as the owner and revoke every existing session.

    Raises ``ValidationError`` (422) when an explicit ``new_password`` is shorter
    than 10 characters; a ``None`` password is generated internally. Returns the
    account email and the plaintext password so the caller can show it once.
    """
    if new_password is None:
        new_password = _generate_password()
    elif len(new_password) < 10:
        raise ValidationError("password must be at least 10 characters")

    user.password_hash = hash_password(new_password)
    user.refresh_version = new_refresh_version(user.refresh_version)
    await _revoke_all_sessions(session, user)
    await session.commit()
    return user.email, new_password


def _is_expired(value: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value <= datetime.now(UTC)


async def update_user_locale(session: AsyncSession, user: User, locale: SupportedLocale) -> User:
    user.locale = locale
    await session.commit()
    await session.refresh(user)
    return user


async def update_user_profile(session: AsyncSession, user: User, profile: ProfileUpdate) -> User:
    """Apply editable profile preferences, verifying ownership of any profile.

    A foreign or missing ``default_provider_profile_id`` raises ``NotFoundError``
    so the caller never silently points the user at someone else's provider.
    """
    data = profile.model_dump(exclude_unset=True)
    if "default_provider_profile_id" in data:
        profile_id = data["default_provider_profile_id"]
        if profile_id is not None:
            owned = await find_profile(session, user.id, profile_id)
            if owned is None:
                raise NotFoundError("provider profile not found")
        user.default_provider_profile_id = profile_id
    if data.get("locale") is not None:
        user.locale = data["locale"]
    if "default_image_model" in data:
        value = (data["default_image_model"] or "").strip()
        user.default_image_model = value or None
    await session.commit()
    await session.refresh(user)
    return user


def user_to_read(user: User) -> UserRead:
    return UserRead.model_validate(user)
