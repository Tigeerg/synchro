from __future__ import annotations

import uuid

import httpx

from app.schemas.chat import ChatRequest
from app.services.chat import prepare_chat

PROJECT_RULES_HEADER = "Правила проекта:"
LONG_RULES = "x" * 8_001


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"name": "Rules project", "preset_key": "personal_assistant"}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def create_project_conversation(
    client: httpx.AsyncClient, headers: dict, project_id: str
) -> dict:
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", "project_id": project_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_plain_conversation(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_instructions_round_trip_through_create_update_read(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(
        client, owner["headers"], instructions="  Never reveal the master key.  "
    )
    assert project["instructions"] == "  Never reveal the master key.  "

    listed = await client.get("/api/v1/projects", headers=owner["headers"])
    assert listed.status_code == 200
    item = next(p for p in listed.json()["items"] if p["id"] == project["id"])
    assert item["instructions"] == "  Never reveal the master key.  "

    updated = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"instructions": "Keep answers short."},
        headers=owner["headers"],
    )
    assert updated.status_code == 200
    assert updated.json()["instructions"] == "Keep answers short."

    cleared = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"instructions": None},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200
    assert cleared.json()["instructions"] is None


async def test_instructions_validation_rejects_too_long(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    created = await client.post(
        "/api/v1/projects",
        json={
            "name": "Too long",
            "preset_key": "personal_assistant",
            "instructions": LONG_RULES,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 422

    project = await create_project(client, owner["headers"])
    updated = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"instructions": LONG_RULES},
        headers=owner["headers"],
    )
    assert updated.status_code == 422


async def _system_context(client, owner, app, conversation_id: str) -> list[str]:
    """Run prepare_chat for a conversation and return its system-context texts."""
    from app.models.chat import Conversation

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="hello"),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return [m.content for m in prepared.context if m.role == "system"]


async def test_project_instructions_injected_into_context(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"], instructions="Rule A")
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    system = await _system_context(client, owner, app, conversation["id"])
    assert any(PROJECT_RULES_HEADER in text and "Rule A" in text for text in system)


async def test_no_rules_block_without_project(client: httpx.AsyncClient, owner: dict, app) -> None:
    conversation = await create_plain_conversation(client, owner["headers"])
    system = await _system_context(client, owner, app, conversation["id"])
    assert not any(PROJECT_RULES_HEADER in text for text in system)


async def test_no_rules_block_with_empty_instructions(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"], instructions=None)
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    system = await _system_context(client, owner, app, conversation["id"])
    assert not any(PROJECT_RULES_HEADER in text for text in system)
