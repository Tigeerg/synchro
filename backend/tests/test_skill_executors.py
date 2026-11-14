from __future__ import annotations

import pytest

from app.services.skills_executors import available_executors_for_skill
from app.skills.registry import (
    Skill,
    _parse_skills,
    can_run_on_server,
    load_skills,
)


def _minimal_entry(key: str = "x") -> dict:
    return {
        "key": key,
        "name": "X",
        "description": "desc",
        "danger": "safe",
        "input_schema": {"type": "object"},
    }


# --- registry: parsing --------------------------------------------------------


def test_parse_executors_and_resource_class_fields() -> None:
    skills = _parse_skills(
        [
            {
                **_minimal_entry("dev_skill"),
                "executors": ["device"],
                "resource_class": "heavy",
            }
        ]
    )
    assert skills[0].executors == ("device",)
    assert skills[0].resource_class == "heavy"


def test_parse_defaults_are_server_and_light() -> None:
    skills = _parse_skills([{**_minimal_entry()}])
    assert skills[0].executors == ("server",)
    assert skills[0].resource_class == "light"


def test_parse_heavy_server_sandbox_skills_only() -> None:
    # Real catalog: the three sandbox skills carry executors + heavy, everything
    # else keeps the server default so the runtime gate is a no-op for them.
    catalog = {skill.key: skill for skill in load_skills()}
    for key in ("run_python", "write_file", "read_file"):
        assert catalog[key].executors == ("server",)
        assert catalog[key].resource_class == "heavy"
    # A chat-management skill stays light/server-ready.
    assert not catalog["web_search"].executors or "server" in catalog["web_search"].executors


def test_rejects_unknown_executor() -> None:
    with pytest.raises(RuntimeError, match="unsupported executor 'carrier'"):
        _parse_skills([{**_minimal_entry(), "executors": ["carrier"]}])


def test_rejects_unknown_resource_class() -> None:
    with pytest.raises(RuntimeError, match="unknown resource_class 'huge'"):
        _parse_skills([{**_minimal_entry(), "resource_class": "huge"}])


def test_rejects_empty_executors() -> None:
    with pytest.raises(RuntimeError, match="non-empty"):
        _parse_skills([{**_minimal_entry(), "executors": []}])


def test_can_run_on_server_helper() -> None:
    server = _parse_skills([{**_minimal_entry()}])[0]
    device = _parse_skills([{**_minimal_entry(), "executors": ["device"]}])[0]
    assert can_run_on_server(server) is True
    assert can_run_on_server(device) is False


# --- availability helper ------------------------------------------------------


async def test_server_skill_is_available() -> None:
    skill = _parse_skills([{**_minimal_entry()}])[0]
    available = await available_executors_for_skill(None, None, {}, skill)
    assert available == frozenset({"server"})


async def test_device_only_skill_not_available_without_device() -> None:
    skill = _parse_skills([{**_minimal_entry("run_python"), "executors": ["device"]}])[0]
    available = await available_executors_for_skill(None, None, {}, skill)
    assert "device" not in available
    assert available == frozenset()


# --- end-to-end: tool-loop gate -----------------------------------------------


class _DeviceSkillProvider:
    name = "device-scripted"

    def __init__(self, call) -> None:
        self._call = call

    async def stream(self, messages, model, tools=()):
        from app.services.ai.base import ProviderChunk

        if not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self._call,), model=model)
        else:
            yield ProviderChunk(text="Готово.", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(self, messages, model, tools=()):
        raise AssertionError("complete is not used in the tool loop")


async def test_device_only_skill_blocked_by_gate(app, owner, client, monkeypatch) -> None:
    from app.services.ai.base import ToolCall

    device_skill = Skill(
        key="speech.tts",
        name="Озвучить",
        description="озвучка ответа",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
        executors=("device",),
        resource_class="light",
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (device_skill,))
    app.state.provider = _DeviceSkillProvider(
        ToolCall(id="call-device", name="speech.tts", arguments="{}")
    )

    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    conversation = response.json()

    stream = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "скажи это голосом"},
        headers=owner["headers"],
    )
    assert stream.status_code == 200, stream.text
    assert "требуется устройство" in stream.text

    runs = await client.get(
        f"/api/v1/conversations/{conversation['id']}/tool-runs", headers=owner["headers"]
    )
    assert runs.status_code == 200
    items = runs.json()["items"]
    run = next((item for item in items if item["skill_key"] == "speech.tts"), None)
    assert run is not None, "gate must record an error-not-ok tool run"
    assert run["status"] == "error"
    assert "требуется устройство" in run["error"]


async def test_server_skill_still_runs_through_gate(app, owner, client) -> None:
    # A default (server) skill passes the gate unconditionally; this guards
    # against regressions where the new gate breaks existing server skills.
    from app.services.ai.base import ToolCall

    app.state.provider = _DeviceSkillProvider(
        ToolCall(id="call-server", name="get_current_time", arguments="{}")
    )
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    conversation = response.json()

    stream = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "which tool now"},
        headers=owner["headers"],
    )
    # get_current_time has no handler in the test harness, but the gate must not
    # be the blocker — the error text must be the handler-missing message, not
    # the device-availability one.
    assert stream.status_code == 200, stream.text
    assert "требуется устройство" not in stream.text
