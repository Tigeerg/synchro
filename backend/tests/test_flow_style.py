from __future__ import annotations

import uuid

import httpx

from app.models.chat import Conversation
from app.services.memory import build_context


async def _flow_for(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.get("/api/v1/flow", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _context_system_contents(app, conversation_id: str) -> list[str]:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        context = await build_context(session, conversation, app.state.settings)
        return [message.content for message in context if message.role == "system"]


async def test_patch_sets_valid_style(client: httpx.AsyncClient, owner: dict) -> None:
    flow = await _flow_for(client, owner["headers"])
    response = await client.patch(
        f"/api/v1/conversations/{flow['id']}",
        json={"style": "brief"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["style"] == "brief"


async def test_patch_rejects_invalid_style(client: httpx.AsyncClient, owner: dict) -> None:
    flow = await _flow_for(client, owner["headers"])
    response = await client.patch(
        f"/api/v1/conversations/{flow['id']}",
        json={"style": "verbose"},
        headers=owner["headers"],
    )
    assert response.status_code == 422, response.text


async def test_detailed_style_added_to_flow_context(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await _flow_for(client, owner["headers"])
    patched = await client.patch(
        f"/api/v1/conversations/{flow['id']}",
        json={"style": "detailed"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200

    contents = await _context_system_contents(app, flow["id"])
    assert any("Отвечай подробно" in content for content in contents)


async def test_brief_style_added_to_flow_context(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await _flow_for(client, owner["headers"])
    await client.patch(
        f"/api/v1/conversations/{flow['id']}",
        json={"style": "brief"},
        headers=owner["headers"],
    )
    contents = await _context_system_contents(app, flow["id"])
    assert any("Отвечай кратко: 1–3 предложения по существу" in content for content in contents)


async def test_default_style_adds_no_instruction(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    flow = await _flow_for(client, owner["headers"])
    contents = await _context_system_contents(app, flow["id"])
    assert not any("1–3 предложения по существу" in content for content in contents)
    assert not any("Отвечай подробно" in content for content in contents)


async def test_style_does_not_affect_standard_chat(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    created = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", "style": "detailed"},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    conversation = created.json()

    patched = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"style": "brief"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    assert patched.json()["style"] == "brief"

    contents = await _context_system_contents(app, conversation["id"])
    assert not any("1–3 предложения по существу" in content for content in contents)
    assert not any("Отвечай подробно" in content for content in contents)


async def test_conversation_read_includes_style(client: httpx.AsyncClient, owner: dict) -> None:
    flow = await _flow_for(client, owner["headers"])
    fetched = await client.get(f"/api/v1/conversations/{flow['id']}", headers=owner["headers"])
    assert fetched.status_code == 200
    assert "style" in fetched.json()
