from __future__ import annotations

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import DeviceKey, User
from app.schemas.agent import AgentTaskCreate
from app.services.agents import create_task, get_owned_task, online_devices_for_capability
from app.services.errors import ServiceError

# Step 3.1 speech routing: poll the dispatched task's DB status (the agent
# reports back through the WebSocket path) with a small interval under a hard,
# user-facing deadline. The task's own timeout is larger; the route bound just
# gates how long the HTTP request may block waiting for a device answer.
_ROUTE_MAX_WAIT_SECONDS = 60.0
_POLL_INTERVAL_SECONDS = 0.25


class SpeechDeviceUnavailableError(ServiceError):
    """A device executor was requested but no online/owned device handled it (503)."""

    status_code = 503
    code = "speech_device_unavailable"


def pick_device(
    devices: list[DeviceKey], requested_device_id: uuid.UUID | None
) -> DeviceKey | None:
    """Select a device by policy.

    ``requested_device_id``, when given, must be satisfied exactly (it is
    already scoped to the current user by the caller); otherwise we fall back
    to the first online capable device. Returns ``None`` when nothing matches.
    """
    if not devices:
        return None
    if requested_device_id is not None:
        for device in devices:
            if device.id == requested_device_id:
                return device
        return None
    return devices[0]


async def dispatch_and_wait(
    session: AsyncSession,
    user: User,
    connections: dict[str, set],
    device: DeviceKey,
    tool: str,
    arguments: dict,
    *,
    kind: str = "mcp",
    timeout_seconds: int,
) -> dict:
    """Create a task on ``device`` and wait for its terminal state.

    ``kind`` selects the task kind created on the device: ``mcp`` (default, the
    speech-routing path) or ``skill_run`` (S4: execution of user/community code
    skills on the device sandbox). Both carry ``tool``/``arguments``.

    Returns ``{executor, device_id, task_id, status, output, error}``. The task
    lifecycle is the same as any agent task: created in the DB, queued when no
    socket is present, dispatched and acknowledged via the WebSocket path; here
    we only observe the result that ``apply_task_result`` persists.
    """
    payload = AgentTaskCreate(
        device_id=device.id,
        kind=kind,
        tool=tool,
        arguments=arguments,
        timeout_seconds=timeout_seconds,
    )
    task = await create_task(session, user, payload, connections)
    deadline = asyncio.get_running_loop().time() + _ROUTE_MAX_WAIT_SECONDS
    while True:
        await asyncio.sleep(_POLL_INTERVAL_SECONDS)
        # ``create_task`` committed and refreshed ``task`` into this session's
        # identity map. The app session factory sets ``expire_on_commit=False``,
        # so the already-loaded ``AgentTask`` is never expired and a plain
        # ``select`` would keep returning the same stale (``sent``/``queued``)
        # object. ``apply_task_result`` persists the terminal state from a
        # separate WS session, so re-read the row on every poll via
        # ``populate_existing`` (targeted at the task only, leaving the rest of
        # the session, e.g. the caller's ``user``, untouched).
        current = await get_owned_task(session, user.id, task.id, populate_existing=True)
        if current.status in ("ok", "failed", "cancelled"):
            return {
                "executor": "device",
                "device_id": str(device.id),
                "task_id": str(current.id),
                "status": current.status,
                "output": current.output,
                "error": current.error,
            }
        if asyncio.get_running_loop().time() >= deadline:
            raise SpeechDeviceUnavailableError("device did not answer within the routing deadline")


async def route_speech(
    session: AsyncSession,
    user: User,
    connections: dict[str, set],
    *,
    capability: str,
    tool: str,
    arguments: dict,
    requested_device_id: uuid.UUID | None,
    timeout_seconds: int,
) -> dict:
    """Route an MCP-capable call to a device when possible.

    Returns the device dispatch result, or ``None`` when no online owned device
    is available so the caller can apply its own fallback policy.
    """
    devices = await online_devices_for_capability(session, user.id, connections, capability)
    device = pick_device(devices, requested_device_id)
    if device is None and requested_device_id is not None and devices:
        raise SpeechDeviceUnavailableError("the requested device is not online")
    if device is None:
        return None
    return await dispatch_and_wait(
        session,
        user,
        connections,
        device,
        tool,
        arguments,
        timeout_seconds=timeout_seconds,
    )
