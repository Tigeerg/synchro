from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.registry import Capability, load_capabilities
from app.core.config import Settings
from app.models.user import DeviceKey, User


def _cloud_available(cap_id: str, settings: Settings, user: User) -> bool:
    """Whether a cloud executor is currently configured for this capability."""
    if cap_id == "search.web":
        return settings.web_search_ready
    if cap_id == "speech.stt":
        return settings.stt_ready
    if cap_id == "speech.tts":
        return settings.tts_piper_enabled or (settings.yandex_tts_enabled and user.is_owner)
    # code.compile / webapp.deploy have no cloud executor configured yet.
    return False


def _hint(cap_id: str) -> str:
    if cap_id == "search.web":
        return "Настройте провайдера веб-поиска."
    if cap_id in ("speech.stt", "speech.tts"):
        return "Подключите устройство или настройте облачный движок."
    return "Подключите устройство с этой возможностью."


async def online_device_capabilities(
    session: AsyncSession,
    user: User,
    connections: dict[str, object],
) -> set[str]:
    """Union of capabilities declared by the user's *online* devices."""
    online_ids: list[uuid.UUID] = []
    for device_id, sockets in connections.items():
        if not sockets:
            continue
        try:
            online_ids.append(uuid.UUID(device_id))
        except ValueError:
            continue
    if not online_ids:
        return set()
    rows = await session.scalars(
        select(DeviceKey).where(
            DeviceKey.user_id == user.id,
            DeviceKey.id.in_(online_ids),
            DeviceKey.revoked_at.is_(None),
        )
    )
    caps: set[str] = set()
    for device in rows:
        caps.update(device.capabilities or [])
    return caps


def _executors_for(
    cap: Capability, settings: Settings, user: User, device_caps: Iterable[str]
) -> list[str]:
    device_set = set(device_caps)
    executors: list[str] = []
    if "server" in cap.executors:
        executors.append("server")
    if "cloud" in cap.executors and _cloud_available(cap.id, settings, user):
        executors.append("cloud")
    if "device" in cap.executors and cap.id in device_set:
        executors.append("device")
    return executors


async def resolve_capabilities(
    session: AsyncSession,
    user: User,
    settings: Settings,
    connections: dict[str, object],
) -> list[dict]:
    device_caps = await online_device_capabilities(session, user, connections)
    result: list[dict] = []
    for cap in load_capabilities():
        executors = _executors_for(cap, settings, user, device_caps)
        available = bool(executors)
        result.append(
            {
                "id": cap.id,
                "name": cap.name,
                "description": cap.description,
                "available": available,
                "executors": executors,
                "hint": "" if available else _hint(cap.id),
            }
        )
    return result
