from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings

logger = logging.getLogger(__name__)
_password_hash = PasswordHash.recommended()

TokenType = Literal["access", "refresh"]


class TokenError(ValueError):
    """Raised when a JWT is invalid, expired or has the wrong type."""


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_jti: str
    refresh_expires_at: datetime


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    token_type: TokenType
    refresh_version: int
    jti: str


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        # The hash may be malformed or use an unsupported algorithm. Never log either value.
        logger.warning("password verification failed", exc_info=True)
        return False


def create_token_pair(user_id: uuid.UUID, refresh_version: int, settings: Settings) -> TokenPair:
    now = datetime.now(UTC)
    access = _encode_token(
        user_id=user_id,
        token_type="access",
        refresh_version=refresh_version,
        lifetime=timedelta(minutes=settings.access_token_minutes),
        settings=settings,
        jti=uuid.uuid4().hex,
        now=now,
    )
    refresh_jti = uuid.uuid4().hex
    refresh_expires_at = now + timedelta(days=settings.refresh_token_days)
    refresh = _encode_token(
        user_id=user_id,
        token_type="refresh",
        refresh_version=refresh_version,
        lifetime=timedelta(days=settings.refresh_token_days),
        settings=settings,
        jti=refresh_jti,
        now=now,
    )
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_minutes * 60,
        refresh_jti=refresh_jti,
        refresh_expires_at=refresh_expires_at,
    )


def decode_token(token: str, settings: Settings, expected_type: TokenType) -> TokenClaims:
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
        )
    except jwt.PyJWTError as exc:
        raise TokenError("invalid token") from exc

    if payload.get("type") != expected_type:
        raise TokenError("wrong token type")

    try:
        user_id = uuid.UUID(str(payload["sub"]))
        refresh_version = int(payload["rv"])
        jti = str(payload["jti"])
    except (KeyError, ValueError, TypeError) as exc:
        raise TokenError("invalid token claims") from exc

    return TokenClaims(
        user_id=user_id,
        token_type=expected_type,
        refresh_version=refresh_version,
        jti=jti,
    )


def _encode_token(
    *,
    user_id: uuid.UUID,
    token_type: TokenType,
    refresh_version: int,
    lifetime: timedelta,
    settings: Settings,
    jti: str,
    now: datetime,
) -> str:
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "rv": refresh_version,
        "iat": now,
        "nbf": now,
        "exp": now + lifetime,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "jti": jti,
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def generate_device_key() -> tuple[str, str, str]:
    """Return (plaintext, prefix, sha256 hash). Plaintext is shown once."""

    plaintext = f"sk_sync_{secrets.token_urlsafe(32)}"
    prefix = plaintext[:16]
    return plaintext, prefix, hash_device_key(plaintext)


def hash_device_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def new_refresh_version(current: int) -> int:
    return current + 1
