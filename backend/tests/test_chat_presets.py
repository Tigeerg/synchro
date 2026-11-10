from __future__ import annotations

import httpx

from app.catalog.loader import get_agent, get_preset


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    # Default: a project without a preset (a plain folder). Tests that need one
    # pass preset_key explicitly.
    payload: dict = {"name": "Folder project", "preset_key": None}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def create_chat(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"model": "test-model"}
    payload.update(overrides)
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_project_without_preset_can_be_created_and_updated(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])

    assert project["preset_key"] is None
    assert project["default_agent_key"] is None
    assert project["agent_keys"] == []
    assert project["agent_models"] == {}
    assert project["preset"] is None
    assert project["agents"] == []

    updated = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"name": "Renamed folder"},
        headers=owner["headers"],
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["name"] == "Renamed folder"
    assert body["preset_key"] is None
    assert body["agent_keys"] == []


async def test_project_without_preset_rejects_invalid_preset(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/projects",
        json={"name": "Bad", "preset_key": "no_such_preset"},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_project_without_preset_rejects_roles(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/projects",
        json={"name": "Bad", "agent_keys": ["curator"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_chat_in_project_without_preset_is_plain_assistant(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])
    chat = await create_chat(client, owner["headers"], project_id=project["id"])

    assert chat["project_id"] == project["id"]
    assert chat["preset_key"] is None
    assert chat["agent_key"] is None
    assert chat["system_prompt"] is None


async def test_chat_with_payload_preset_gets_catalog_preset_and_default_agent(
    client: httpx.AsyncClient, owner: dict
) -> None:
    chat = await create_chat(client, owner["headers"], preset_key="legal")
    preset = get_preset("legal")
    agent = get_agent(preset.default_agent_keys[0]) if preset is not None else None
    assert preset is not None and agent is not None

    assert chat["preset_key"] == "legal"
    assert chat["agent_key"] == preset.default_agent_keys[0]
    # The composed prompt (base instructions + role) stays server-side.
    assert chat["system_prompt"] is None


async def test_chat_with_preset_and_explicit_agent_uses_that_role(
    client: httpx.AsyncClient, owner: dict
) -> None:
    chat = await create_chat(client, owner["headers"], preset_key="legal", agent_key="lawyer")
    preset = get_preset("legal")
    agent = get_agent("lawyer")
    assert preset is not None and agent is not None

    assert chat["preset_key"] == "legal"
    assert chat["agent_key"] == "lawyer"
    # The composed prompt (base instructions + role) stays server-side.
    assert chat["system_prompt"] is None


async def test_existing_project_chat_keeps_its_own_preset(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"], preset_key="personal_assistant")
    chat = await create_chat(
        client, owner["headers"], project_id=project["id"], preset_key="legal", agent_key="lawyer"
    )
    legal = get_preset("legal")
    lawyer = get_agent("lawyer")
    assert legal is not None and lawyer is not None
    assert chat["project_id"] == project["id"]
    assert chat["preset_key"] == "legal"
    assert chat["system_prompt"] is None

    # Changing the project's preset leaves the chat's own binding intact.
    switched = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"preset_key": "software_development"},
        headers=owner["headers"],
    )
    assert switched.status_code == 200
    refetched = await client.get(f"/api/v1/conversations/{chat['id']}", headers=owner["headers"])
    assert refetched.status_code == 200
    body = refetched.json()
    assert body["preset_key"] == "legal"
    assert body["agent_key"] == "lawyer"
    assert body["system_prompt"] is None


async def test_no_preset_project_has_empty_agent_models(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])
    assert project["agent_models"] == {}

    fetched = await client.get(f"/api/v1/projects/{project['id']}", headers=owner["headers"])
    assert fetched.status_code == 200
    assert fetched.json()["agent_models"] == {}
    assert fetched.json()["agent_keys"] == []
    assert fetched.json()["preset"] is None
