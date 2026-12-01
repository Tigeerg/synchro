from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_current_user, get_session
from app.core.config import Settings
from app.models.user import User
from app.schemas.server_connections import (
    ServerConnectionCreate,
    ServerConnectionRead,
    ServerConnectionUpdate,
)
from app.services.server_connections import (
    create_connection,
    delete_connection,
    get_owned_connection,
    list_connections,
    update_connection,
)
from app.services.ssh_client import SSHError, run_ssh_command_blocking

router = APIRouter(prefix="/server-connections", tags=["server-connections"])


class ServerConnectionList(BaseModel):
    items: list[ServerConnectionRead] = []


class SSHTestResult(BaseModel):
    ok: bool
    detail: str


@router.get("", response_model=ServerConnectionList)
async def get_server_connections(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ServerConnectionList:
    return ServerConnectionList(items=await list_connections(session, user))


@router.post("", response_model=ServerConnectionRead, status_code=201)
async def post_server_connection(
    payload: ServerConnectionCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ServerConnectionRead:
    return await create_connection(session, settings, user, payload)


@router.get("/{connection_id}", response_model=ServerConnectionRead)
async def get_server_connection(
    connection_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ServerConnectionRead:
    connection = await get_owned_connection(session, user, connection_id)
    from app.services.server_connections import connection_to_read

    return connection_to_read(connection)


@router.patch("/{connection_id}", response_model=ServerConnectionRead)
async def patch_server_connection(
    connection_id: uuid.UUID,
    payload: ServerConnectionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> ServerConnectionRead:
    return await update_connection(session, settings, user, connection_id, payload)


@router.delete("/{connection_id}", status_code=204)
async def remove_server_connection(
    connection_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_connection(session, user, connection_id)


@router.post("/{connection_id}/test", response_model=SSHTestResult)
async def test_server_connection(
    connection_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SSHTestResult:
    """Handshake + `echo ok` probe so the owner can verify a profile in the UI.

    Never returns key material; errors are plain, user-presentable SSH messages.
    """
    connection = await get_owned_connection(session, user, connection_id)
    try:
        result = run_ssh_command_blocking(connection, settings.secrets_key, "echo ok", timeout=20.0)
    except SSHError as exc:
        return SSHTestResult(ok=False, detail=str(exc))
    ok = result.exit_code == 0 and result.stdout.strip() == "ok"
    detail = (
        "подключение и команда выполнены"
        if ok
        else (f"команда завершилась с кодом {result.exit_code}")
    )
    return SSHTestResult(ok=ok, detail=detail)
