"""Availability of a skill's executors (skill trust-tiers plan, Part G).

A skill declares the executors it may run on: ``server``, ``cloud`` and/or
``device`` (subset of the fixed set in ``Skill.executors``). The runtime gate in
the tool loop (``app/services/chat.py``) refuses to dispatch a skill whose
declared executors are all currently unavailable (no online device, no cloud
config). This module computes that availability so the gate and any UI can agree
on the honest answer.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.models.user import User
from app.services.agents import online_devices_for_capability
from app.services.capabilities import _cloud_available
from app.skills.registry import Skill

# Maps a skill key to the capability id whose device/cloud readiness determines
# executor availability. Unused for S1 (all catalog skills are server-side) but
# future-proof for later device skills (speech.*, code.compile, etc.).
_CAPABILITY_FOR_SKILL: dict[str, str] = {
    "run_python": "code.compile",
    "write_file": "code.compile",
    "read_file": "code.compile",
    "speech.stt": "speech.stt",
    "speech.tts": "speech.tts",
}


async def available_executors_for_skill(
    session,
    user: User,
    connections: dict[str, set],
    skill: Skill,
    settings: Settings | None = None,
) -> frozenset[str]:
    """The subset of ``skill.executors`` currently available.

    ``server`` is authoritative: any skill that lists it is available whenever
    skill dispatch itself is (server presence implies dispatch happens here).
    ``cloud`` requires the mapped capability's cloud config. ``device`` requires
    at least one online device declaring the mapped capability.
    """
    cfg = settings or get_settings()
    result: set[str] = set()

    if "server" in skill.executors:
        result.add("server")

    # Cloud and device availability both need a real user context (the platform
    # reads per-user key config and device ownership); without one they are
    # conservatively treated as unavailable.
    if user is None:
        return frozenset(result)

    if "cloud" in skill.executors:
        cap_id = _CAPABILITY_FOR_SKILL.get(skill.key)
        if cap_id and _cloud_available(cap_id, cfg, user):
            result.add("cloud")

    if "device" in skill.executors:
        cap_id = _CAPABILITY_FOR_SKILL.get(skill.key)
        if cap_id and await online_devices_for_capability(session, user.id, connections, cap_id):
            result.add("device")

    return frozenset(result)
