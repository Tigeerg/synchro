from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.secrets import SecretsNotConfigured, encrypt_secret, secret_hint
from app.models.server_connection import ServerConnection
from app.models.user import User
from app.schemas.server_connections import (
    ServerConnectionCreate,
    ServerConnectionRead,
    ServerConnectionUpdate,
)
from app.services.errors import (
    ConflictError,
    NotFoundError,
    SecretsUnavailableError,
    ValidationError,
)

AUTH_KINDS = ("key", "password")


def connection_to_read(connection: ServerConnection) -> ServerConnectionRead:
    return ServerConnectionRead(
        id=connection.id,
        name=connection.name,
        host=connection.host,
        port=connection.port,
        username=connection.username,
        auth_kind=connection.auth_kind,
        has_auth=bool(connection.key_encrypted or connection.password_encrypted),
        auth_hint=connection.auth_hint,
        note=connection.note,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


def _encrypt(settings: Settings, value: str) -> str:
    try:
        return encrypt_secret(value, settings.secrets_key)
    except SecretsNotConfigured as exc:
        raise SecretsUnavailableError(str(exc)) from exc


def _clean_auth(
    settings: Settings,
    *,
    auth_kind: str,
    key: str | None,
    passphrase: str | None,
    password: str | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Validate auth material and return encrypted columns + the owner hint.

    Exactly one secret kind must carry material: ``key`` for auth_kind=key,
    ``password`` for auth_kind=password. The hint is derived from the secret so
    the owner can tell keys apart without the API ever returning them.
    """
    key = (key or "").strip()
    passphrase = (passphrase or "").strip()
    password = (password or "").strip()
    if auth_kind not in AUTH_KINDS:
        raise ValidationError("auth_kind must be 'key' or 'password'")
    if auth_kind == "key":
        if not key:
            raise ValidationError("private key is required for key authentication")
        if password:
            raise ValidationError("password must not be set for key authentication")
        secret = key
    else:
        if not password:
            raise ValidationError("password is required for password authentication")
        if key or passphrase:
            raise ValidationError("key material must not be set for password authentication")
        secret = password
    return (
        _encrypt(settings, key) if key else None,
        _encrypt(settings, passphrase) if passphrase else None,
        _encrypt(settings, password) if password else None,
        secret_hint(secret),
    )


async def find_connection(
    session: AsyncSession, user_id: uuid.UUID, connection_id: uuid.UUID | None
) -> ServerConnection | None:
    if connection_id is None:
        return None
    return await session.scalar(
        select(ServerConnection).where(
            ServerConnection.id == connection_id,
            ServerConnection.user_id == user_id,
        )
    )


async def get_owned_connection(
    session: AsyncSession, user: User, connection_id: uuid.UUID
) -> ServerConnection:
    connection = await find_connection(session, user.id, connection_id)
    if connection is None:
        # Same 404 for other people's profiles and missing ones (no existence leak).
        raise NotFoundError("server connection not found")
    return connection


async def _ensure_name_available(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    *,
    exclude_id: uuid.UUID | None = None,
) -> None:
    conditions = [ServerConnection.user_id == user_id, ServerConnection.name == name]
    if exclude_id is not None:
        conditions.append(ServerConnection.id != exclude_id)
    existing = await session.scalar(select(ServerConnection.id).where(*conditions))
    if existing is not None:
        raise ConflictError("server connection name already exists")


async def list_connections(session: AsyncSession, user: User) -> list[ServerConnectionRead]:
    rows = await session.scalars(
        select(ServerConnection)
        .where(ServerConnection.user_id == user.id)
        .order_by(ServerConnection.created_at.asc(), ServerConnection.name.asc())
    )
    return [connection_to_read(row) for row in rows]


async def create_connection(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: ServerConnectionCreate,
) -> ServerConnectionRead:
    name = payload.name.strip()
    await _ensure_name_available(session, user.id, name)
    key_enc, passphrase_enc, password_enc, hint = _clean_auth(
        settings,
        auth_kind=payload.auth_kind,
        key=payload.key,
        passphrase=payload.passphrase,
        password=payload.password,
    )
    connection = ServerConnection(
        user_id=user.id,
        name=name,
        host=payload.host.strip(),
        port=payload.port,
        username=payload.username.strip(),
        auth_kind=payload.auth_kind,
        key_encrypted=key_enc,
        passphrase_encrypted=passphrase_enc,
        password_encrypted=password_enc,
        auth_hint=hint,
        note=(payload.note or "").strip() or None,
        restrictions={},
    )
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    return connection_to_read(connection)


async def update_connection(
    session: AsyncSession,
    settings: Settings,
    user: User,
    connection_id: uuid.UUID,
    payload: ServerConnectionUpdate,
) -> ServerConnectionRead:
    connection = await get_owned_connection(session, user, connection_id)
    if payload.name is not None:
        name = payload.name.strip()
        await _ensure_name_available(session, user.id, name, exclude_id=connection.id)
        connection.name = name
    if payload.host is not None:
        host = payload.host.strip()
        if not host:
            raise ValidationError("host must not be empty")
        connection.host = host
    if payload.port is not None:
        connection.port = payload.port
    if payload.username is not None:
        connection.username = payload.username.strip()
    if payload.note is not None:
        connection.note = payload.note.strip() or None
    if payload.auth_kind is not None:
        connection.auth_kind = payload.auth_kind

    auth_changed = (
        payload.key is not None
        or payload.passphrase is not None
        or payload.password is not None
        or payload.auth_kind is not None
    )
    if auth_changed:
        key_enc, passphrase_enc, password_enc, hint = _clean_auth(
            settings,
            auth_kind=connection.auth_kind,
            key=payload.key,
            passphrase=payload.passphrase,
            password=payload.password,
        )
        connection.key_encrypted = key_enc
        connection.passphrase_encrypted = passphrase_enc
        connection.password_encrypted = password_enc
        connection.auth_hint = hint
    await session.commit()
    await session.refresh(connection)
    return connection_to_read(connection)


async def delete_connection(session: AsyncSession, user: User, connection_id: uuid.UUID) -> None:
    connection = await get_owned_connection(session, user, connection_id)
    await session.delete(connection)
    await session.commit()
