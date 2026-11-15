from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.capabilities.registry import known_capability_ids
from app.core.security import hash_device_key
from app.models.user import DeviceKey, User
from app.schemas.agent import AgentTaskCreate, AgentTaskList, AgentTaskRead
from app.services.agents import (
    apply_task_ack,
    apply_task_log,
    apply_task_result,
    cancel_task,
    create_task,
    flush_queued,
    get_owned_task,
    list_tasks,
)
from app.services.user_skills import build_skill_diff

router = APIRouter(prefix="/agent", tags=["agent"])

AGENT_HELLO_TIMEOUT = 10.0
AGENT_PING_INTERVAL = 20.0
AGENT_DEADLINE = 60.0


# --- Owner-scoped task REST API ------------------------------------------


@router.post("/tasks", response_model=AgentTaskRead, status_code=201)
async def post_task(
    payload: AgentTaskCreate,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentTaskRead:
    task = await create_task(session, user, payload, request.app.state.agent_connections)
    return AgentTaskRead.model_validate(task)


@router.get("/tasks", response_model=AgentTaskList)
async def get_tasks(
    device_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentTaskList:
    return await list_tasks(session, user, device_id, limit)


@router.get("/tasks/{task_id}", response_model=AgentTaskRead)
async def get_one_task(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentTaskRead:
    task = await get_owned_task(session, user.id, task_id)
    return AgentTaskRead.model_validate(task)


@router.post("/tasks/{task_id}/cancel", response_model=AgentTaskRead)
async def cancel_one_task(
    task_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgentTaskRead:
    task = await cancel_task(session, user, task_id, request.app.state.agent_connections)
    return AgentTaskRead.model_validate(task)


# --- Device WebSocket (Step 3 frozen protocol) ----------------------------


@router.websocket("/ws")
async def agent_ws(websocket: WebSocket) -> None:
    app = websocket.app
    await websocket.accept()
    factory = app.state.db.session_factory
    connections: dict[str, set] = app.state.agent_connections
    device_id: str | None = None
    session: AsyncSession | None = None
    try:
        hello = await _receive_with_timeout(websocket, AGENT_HELLO_TIMEOUT)
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            await websocket.close(code=4401)
            return
        session = factory()
        device = await _authenticate_device(session, hello)
        if device is None:
            # Deliberately one message path for "unknown" and "revoked" so the
            # plaintext device key can never be probed via timing or details.
            await websocket.close(code=4401)
            return
        device_id = str(device.id)
        device.last_used_at = datetime.now(UTC)
        # Step 3.1 (Э5): record the capabilities the agent declared.
        declared = hello.get("capabilities")
        if isinstance(declared, list):
            known = known_capability_ids()
            device.capabilities = [
                cap for cap in declared if isinstance(cap, str) and cap in known
            ][:32]
        await session.commit()
        await websocket.send_json(
            {"type": "hello_ok", "protocol_version": 1, "device_id": device_id}
        )
        sockets = connections.setdefault(device_id, set())
        sockets.add(websocket)
        await flush_queued(session, device.id, sockets)

        last_activity = time.monotonic()
        last_ping = time.monotonic()
        while True:
            try:
                timeout = max(0.1, AGENT_PING_INTERVAL - (time.monotonic() - last_ping))
                async with asyncio.timeout(timeout):
                    msg = await websocket.receive_json()
            except TimeoutError:
                if time.monotonic() - last_activity >= AGENT_DEADLINE:
                    await websocket.close(code=1000)
                    return
                await websocket.send_json({"type": "ping", "ts": int(time.time() * 1000)})
                last_ping = time.monotonic()
                continue
            last_activity = time.monotonic()
            await _handle_client_message(session, device, websocket, msg)
    except WebSocketDisconnect:
        pass
    finally:
        if device_id and connections.get(device_id):
            connections[device_id].discard(websocket)
            if not connections[device_id]:
                connections.pop(device_id, None)
        if session is not None:
            await session.close()


async def _receive_with_timeout(websocket: WebSocket, seconds: float):
    try:
        async with asyncio.timeout(seconds):
            return await websocket.receive_json()
    except TimeoutError:
        return None


async def _authenticate_device(session: AsyncSession, hello: dict) -> DeviceKey | None:
    device_key = hello.get("device_key")
    if not isinstance(device_key, str) or not device_key:
        return None
    key_hash = hash_device_key(device_key)
    return await session.scalar(
        select(DeviceKey).where(DeviceKey.key_hash == key_hash, DeviceKey.revoked_at.is_(None))
    )


async def _handle_client_message(
    session: AsyncSession, device: DeviceKey, ws: WebSocket, msg: dict
) -> None:
    if not isinstance(msg, dict):
        return
    mtype = msg.get("type")
    if mtype == "pong":
        return
    if mtype == "get_diff":
        since = msg.get("since")
        since = since if isinstance(since, str) and since else None
        diff = await build_skill_diff(session, device.user_id, since)
        await ws.send_json({"type": "skills_diff", **diff})
    elif mtype == "task_ack":
        await apply_task_ack(session, msg, device_id=device.id)
    elif mtype == "task_log":
        await apply_task_log(session, msg, device_id=device.id)
    elif mtype == "task_result":
        task_id = _parse_uuid(msg.get("id"))
        if task_id is None:
            return
        await apply_task_result(
            session,
            task_id,
            status=str(msg.get("status") or "failed"),
            exit_code=_optional_int(msg.get("exit_code")),
            output=msg.get("output") if isinstance(msg.get("output"), str) else None,
            error=msg.get("error") if isinstance(msg.get("error"), str) else None,
            device_id=device.id,
        )


def _parse_uuid(value) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _optional_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
