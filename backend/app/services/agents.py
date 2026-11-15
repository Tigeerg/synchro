from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import AgentTask
from app.models.user import DeviceKey, User
from app.schemas.agent import AgentTaskCreate, AgentTaskList, AgentTaskRead
from app.services.errors import NotFoundError

# Protocol-trimmed ceiling for accumulated task output (Step 3: 100 KB target,
# 200 KB hard limit). Prevents a long-running task from bloating the DB row.
MAX_TASK_OUTPUT = 200 * 1024

_TERMINAL_STATUSES = frozenset({"ok", "failed", "cancelled"})


async def get_owned_device(
    session: AsyncSession, user_id: uuid.UUID, device_id: uuid.UUID
) -> DeviceKey:
    device = await session.scalar(
        select(DeviceKey).where(
            DeviceKey.id == device_id,
            DeviceKey.user_id == user_id,
            DeviceKey.revoked_at.is_(None),
        )
    )
    if device is None:
        raise NotFoundError("device not found")
    return device


async def get_owned_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    *,
    populate_existing: bool = False,
) -> AgentTask:
    stmt = select(AgentTask).where(AgentTask.id == task_id, AgentTask.user_id == user_id)
    if populate_existing:
        # Re-read the row and overwrite the identity-mapped instance, so a
        # caller polling an already-loaded task sees external (committed by a
        # separate session) changes instead of a stale snapshot.
        stmt = stmt.execution_options(populate_existing=True)
    task = await session.scalar(stmt)
    if task is None:
        raise NotFoundError("task not found")
    return task


async def create_task(
    session: AsyncSession,
    user: User,
    payload: AgentTaskCreate,
    connections: dict[str, set],
) -> AgentTask:
    device = await get_owned_device(session, user.id, payload.device_id)
    task = AgentTask(
        user_id=user.id,
        device_id=device.id,
        kind=payload.kind,
        argv=payload.argv or [],
        cwd=payload.cwd,
        tool=payload.tool,
        arguments=payload.arguments,
        timeout_seconds=payload.timeout_seconds,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

    sockets = connections.get(str(device.id))
    if sockets:
        await _send_to_sockets(sockets, _task_message(task))
        task.status = "sent"
        task.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(task)
    return task


async def list_tasks(
    session: AsyncSession, user: User, device_id: uuid.UUID | None, limit: int
) -> AgentTaskList:
    stmt = select(AgentTask).where(AgentTask.user_id == user.id)
    if device_id is not None:
        stmt = stmt.where(AgentTask.device_id == device_id)
    stmt = stmt.order_by(AgentTask.created_at.desc()).limit(limit)
    rows = await session.scalars(stmt)
    return AgentTaskList(items=[AgentTaskRead.model_validate(row) for row in rows])


async def cancel_task(
    session: AsyncSession,
    user: User,
    task_id: uuid.UUID,
    connections: dict[str, set],
) -> AgentTask:
    task = await get_owned_task(session, user.id, task_id)
    sockets = connections.get(str(task.device_id))
    if sockets:
        await _send_to_sockets(sockets, {"type": "cancel", "id": str(task.id)})
    task.status = "cancelled"
    task.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(task)
    return task


async def flush_queued(session: AsyncSession, device_id: uuid.UUID, sockets: set) -> None:
    """Deliver any queued tasks to a freshly connected device."""
    rows = await session.scalars(
        select(AgentTask)
        .where(AgentTask.device_id == device_id, AgentTask.status == "queued")
        .order_by(AgentTask.created_at)
    )
    tasks = list(rows)
    for task in tasks:
        await _send_to_sockets(sockets, _task_message(task))
        task.status = "sent"
        task.updated_at = datetime.now(UTC)
    if tasks:
        await session.commit()


async def apply_task_ack(
    session: AsyncSession, msg: dict, *, device_id: uuid.UUID | None = None
) -> None:
    task_id = _task_id_from_msg(msg)
    if task_id is None:
        return
    task = await session.get(AgentTask, task_id)
    if task is None or (device_id is not None and task.device_id != device_id):
        return
    if task.status in ("queued", "sent"):
        task.status = "running"
        task.updated_at = datetime.now(UTC)
        await session.commit()


async def apply_task_log(
    session: AsyncSession, msg: dict, *, device_id: uuid.UUID | None = None
) -> None:
    task_id = _task_id_from_msg(msg)
    text = msg.get("text")
    if task_id is None or not isinstance(text, str) or not text:
        return
    task = await session.get(AgentTask, task_id)
    if task is None or (device_id is not None and task.device_id != device_id):
        return
    task.output = f"{task.output or ''}{text}"[-MAX_TASK_OUTPUT:]
    task.updated_at = datetime.now(UTC)
    await session.commit()


async def apply_task_result(
    session: AsyncSession,
    task_id: uuid.UUID,
    *,
    status: str,
    exit_code: int | None,
    output: str | None,
    error: str | None,
    device_id: uuid.UUID | None = None,
) -> AgentTask | None:
    task = await session.get(AgentTask, task_id)
    if task is None or (device_id is not None and task.device_id != device_id):
        return None
    task.status = status if status in _TERMINAL_STATUSES else task.status
    task.exit_code = exit_code
    task.error = error
    if output:
        task.output = f"{task.output or ''}{output}"[-MAX_TASK_OUTPUT:]
    task.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(task)
    return task


def _task_id_from_msg(msg: dict) -> uuid.UUID | None:
    raw = msg.get("id")
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        return None


def _task_message(task: AgentTask) -> dict:
    message = {
        "type": "task",
        "id": str(task.id),
        "kind": task.kind,
        "argv": task.argv,
        "cwd": task.cwd,
        "timeout_seconds": task.timeout_seconds,
    }
    if task.kind in ("mcp", "skill_run"):
        message["tool"] = task.tool
        message["arguments"] = task.arguments
    return message


async def online_devices_for_capability(
    session: AsyncSession,
    user_id: uuid.UUID,
    connections: dict[str, set],
    capability: str,
) -> list[DeviceKey]:
    """The user's online, non-revoked devices that declared ``capability``.

    In-memory ``agent_connections`` keyed by ``str(device_id)`` is the source of
    truth for liveness; DB rows are re-fetched to scope by the current user and
    exclude revoked devices and any declared capability that slipped past the
    ``hello`` filter into the catalog set.
    """
    online_ids: list[uuid.UUID] = []
    for device_id, sockets in connections.items():
        if not sockets:
            continue
        try:
            online_ids.append(uuid.UUID(device_id))
        except ValueError:
            continue
    if not online_ids:
        return []
    rows = await session.scalars(
        select(DeviceKey).where(
            DeviceKey.user_id == uuid.UUID(str(user_id)),
            DeviceKey.id.in_(online_ids),
            DeviceKey.revoked_at.is_(None),
        )
    )
    devices = [device for device in rows if capability in (device.capabilities or [])]
    devices.sort(key=lambda device: device.created_at or datetime.min.replace(tzinfo=UTC))
    return devices


async def _send_to_sockets(sockets: set, message: dict) -> None:
    # Each WebSocket.send_json is independent; a dead socket raises and is
    # dropped so a single failing peer does not stall task dispatch.
    dead: list = []
    for ws in sockets:
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        sockets.discard(ws)


async def push_to_user_devices(
    session: AsyncSession,
    user_id: uuid.UUID,
    connections: dict[str, set] | None,
    message: dict,
) -> None:
    """Best-effort notify of ``message`` to every online, non-revoked device.

    In-memory ``agent_connections`` keyed by ``str(device_id)`` is the liveness
    source of truth; DB rows are re-fetched to scope by the current user and
    exclude revoked devices. No-op when ``connections`` is None or no device of
    the user is currently connected.
    """
    if not connections:
        return
    rows = await session.scalars(
        select(DeviceKey).where(
            DeviceKey.user_id == uuid.UUID(str(user_id)),
            DeviceKey.revoked_at.is_(None),
        )
    )
    for device in rows:
        sockets = connections.get(str(device.id))
        if sockets:
            await _send_to_sockets(sockets, message)
