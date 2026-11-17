from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx

from app.models.user import User
from app.services.ai.base import ProviderChunk, ProviderMessage
from app.services.ai.openai_compatible import OpenAICompatibleProvider
from app.services.conversations import get_owned_conversation
from app.services.provider_resolution import resolve_conversation_provider
from tests.conftest import register_second_user

SECRETS_KEY = "provider-secrets-key-at-least-32-characters"


class SentinelProvider:
    name = "sentinel"

    async def stream(
        self, messages: list[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]:
        yield ProviderChunk()

    async def complete(self, messages: list[ProviderMessage], model: str):
        raise AssertionError("not used")


async def create_profile(
    client: httpx.AsyncClient, headers: dict, *, name: str, models: list[str]
) -> dict:
    response = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": name,
            "kind": "openai_compatible",
            "base_url": "https://provider.test/v1",
            "api_key": "sk-test-key-0000",
            "models": models,
            "default_model": models[0],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_conversation(client: httpx.AsyncClient, headers: dict, **payload) -> dict:
    payload.setdefault("model", "test-model")
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _resolve_default(client: httpx.AsyncClient, app, owner: dict, conversation_id: str):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = await get_owned_conversation(session, user, uuid.UUID(conversation_id))
        sentinel = SentinelProvider()
        resolved = await resolve_conversation_provider(
            session,
            app.state.settings,
            conversation,
            default_provider=sentinel,  # type: ignore[arg-type]
        )
        return resolved


async def test_patch_sets_default_provider_profile(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Default", models=["m-d"])

    response = await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["default_provider_profile_id"] == profile["id"]

    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.status_code == 200
    assert me.json()["default_provider_profile_id"] == profile["id"]


async def test_patch_clears_default_provider_profile(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Gone", models=["m-g"])
    set_profile = await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert set_profile.status_code == 200

    cleared = await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": None},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200
    assert cleared.json()["default_provider_profile_id"] is None


async def test_patch_rejects_foreign_default_profile(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    other = await register_second_user(client)
    foreign = await create_profile(client, other["headers"], name="Foreign", models=["m-f"])

    response = await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": foreign["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 404, response.text


async def test_chat_without_profile_uses_default_provider(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Default", models=["m-d"])
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    conversation = await create_conversation(client, owner["headers"], model="m-d")

    resolved = await _resolve_default(client, app, owner, conversation["id"])
    assert resolved.profile is not None
    assert str(resolved.profile.id) == profile["id"]
    assert isinstance(resolved.provider, OpenAICompatibleProvider)


async def test_explicit_conversation_profile_beats_default(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    default = await create_profile(client, owner["headers"], name="Default", models=["m-d"])
    explicit = await create_profile(client, owner["headers"], name="Explicit", models=["m-e"])
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": default["id"]},
        headers=owner["headers"],
    )
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=explicit["id"], model="m-e"
    )

    resolved = await _resolve_default(client, app, owner, conversation["id"])
    assert resolved.profile is not None
    assert str(resolved.profile.id) == explicit["id"]


async def test_project_chat_prefers_project_profile_over_default(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    default = await create_profile(client, owner["headers"], name="Default", models=["m-d"])
    project_profile = await create_profile(client, owner["headers"], name="Project", models=["m-p"])
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": default["id"]},
        headers=owner["headers"],
    )
    project_response = await client.post(
        "/api/v1/projects",
        json={
            "name": "P",
            "preset_key": "personal_assistant",
            "provider_profile_id": project_profile["id"],
        },
        headers=owner["headers"],
    )
    assert project_response.status_code == 201, project_response.text
    conversation = await create_conversation(
        client, owner["headers"], project_id=project_response.json()["id"], model="m-p"
    )

    resolved = await _resolve_default(client, app, owner, conversation["id"])
    assert resolved.profile is not None
    assert str(resolved.profile.id) == project_profile["id"]


async def test_without_default_falls_back_to_global(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await create_conversation(client, owner["headers"])
    resolved = await _resolve_default(client, app, owner, conversation["id"])
    assert resolved.profile is None
    assert resolved.provider.name == "sentinel"


async def test_new_chat_snapshots_user_default_profile(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Default", models=["m-d"])
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )

    conversation = await create_conversation(client, owner["headers"], model="m-d")
    assert conversation["provider_profile_id"] == profile["id"]
    assert conversation["model"] == "m-d"
    assert conversation["project_id"] is None


async def test_models_without_param_returns_default_profile(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_profile(client, owner["headers"], name="Default", models=["m-a", "m-b"])
    await client.patch(
        "/api/v1/auth/profile",
        json={"default_provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )

    response = await client.get("/api/v1/models", headers=owner["headers"])
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openai_compatible"
    assert body["default_model"] == "m-a"  # profile default, not the global one
    assert [item["id"] for item in body["models"]] == ["m-a", "m-b"]


async def test_models_without_default_profile_uses_global(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    response = await client.get("/api/v1/models", headers=owner["headers"])
    assert response.status_code == 200
    assert response.json()["default_model"] == app.state.settings.default_model
    assert [item["id"] for item in response.json()["models"]] == app.state.settings.model_list


async def test_me_includes_default_provider_field(client: httpx.AsyncClient, owner: dict) -> None:
    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.status_code == 200
    assert me.json()["default_provider_profile_id"] is None
