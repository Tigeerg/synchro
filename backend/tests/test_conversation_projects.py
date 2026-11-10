from __future__ import annotations

import httpx

from app.catalog.loader import get_agent, get_preset
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation


async def create_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_standard_chat_can_be_assigned_to_a_project(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"], preset_key="software_development")
    chat = await create_chat(client, owner["headers"])

    response = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    assert body["project_name"] == project["name"]
    assert body["preset_key"] is None
    assert body["agent_key"] == project["default_agent_key"]
    preset = get_preset(project["preset_key"])
    agent = get_agent(project["default_agent_key"])
    assert preset is not None and agent is not None
    # The composed project prompt stays server-side (Idea #16).
    assert body["system_prompt"] is None


async def test_project_chat_moves_to_another_project_and_detaches(
    client: httpx.AsyncClient, owner: dict
) -> None:
    first = await create_project(
        client, owner["headers"], name="First", preset_key="personal_assistant"
    )
    second = await create_project(
        client, owner["headers"], name="Second", preset_key="software_development"
    )
    chat = await create_project_conversation(
        client, owner["headers"], first["id"], agent_key=first["default_agent_key"]
    )

    moved = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": second["id"]},
        headers=owner["headers"],
    )
    assert moved.status_code == 200, moved.text
    body = moved.json()
    assert body["project_id"] == second["id"]
    assert body["agent_key"] == second["default_agent_key"]
    preset = get_preset(second["preset_key"])
    agent = get_agent(second["default_agent_key"])
    assert preset is not None and agent is not None
    # The composed project prompt stays server-side (Idea #16).
    assert body["system_prompt"] is None

    detached = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": None},
        headers=owner["headers"],
    )
    assert detached.status_code == 200, detached.text
    body = detached.json()
    assert body["project_id"] is None
    assert body["project_name"] is None
    assert body["agent_key"] is None
    assert body["preset_key"] is None
    assert body["system_prompt"] is None
    assert body["provider_profile_id"] is None
    assert body["model"] == "test-model"


async def test_thematic_chat_can_be_assigned_to_a_project(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"], preset_key="personal_assistant")
    thematic = await client.post(
        "/api/v1/conversations",
        json={"preset_key": "personal_assistant", "model": "test-model"},
        headers=owner["headers"],
    )
    assert thematic.status_code == 201, thematic.text
    chat = thematic.json()
    assert chat["preset_key"] == "personal_assistant"

    response = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    assert body["preset_key"] is None
    assert body["agent_key"] == project["default_agent_key"]


async def test_flow_chat_cannot_be_moved_to_a_project(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])
    flow = await client.get("/api/v1/flow", headers=owner["headers"])
    assert flow.status_code == 200, flow.text

    response = await client.patch(
        f"/api/v1/conversations/{flow.json()['id']}",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )

    assert response.status_code == 409
    assert "Flow" in response.text


async def test_flow_chat_can_change_model(client: httpx.AsyncClient, owner: dict) -> None:
    flow = await client.get("/api/v1/flow", headers=owner["headers"])
    flow_id = flow.json()["id"]

    changed = await client.patch(
        f"/api/v1/conversations/{flow_id}",
        json={"model": "test-model-2"},
        headers=owner["headers"],
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["model"] == "test-model-2"

    invalid = await client.patch(
        f"/api/v1/conversations/{flow_id}",
        json={"model": "no-such-model"},
        headers=owner["headers"],
    )
    assert invalid.status_code == 409


async def test_cannot_assign_someone_elses_project(client: httpx.AsyncClient, owner: dict) -> None:
    second = await register_second_user(client)
    foreign = await create_project(client, second["headers"], name="Foreign")
    chat = await create_chat(client, owner["headers"])

    response = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": foreign["id"]},
        headers=owner["headers"],
    )

    assert response.status_code == 404


async def test_assigning_project_keeps_custom_agent_when_it_is_available(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"], preset_key="software_development")
    agent_key = project["agent_keys"][-1]
    chat = await create_chat(client, owner["headers"])

    response = await client.patch(
        f"/api/v1/conversations/{chat['id']}",
        json={"project_id": project["id"], "agent_key": agent_key},
        headers=owner["headers"],
    )

    assert response.status_code == 200, response.text
    assert response.json()["agent_key"] == agent_key
