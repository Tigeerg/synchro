from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.services.ai.base import ProviderChunk, ProviderMessage
from app.services.ai.factory import ProviderConfig, create_provider
from app.services.ai.mock import MockProvider
from app.services.ai.openai_compatible import OpenAICompatibleProvider
from app.services.conversations import get_owned_conversation
from app.services.provider_resolution import (
    ProviderConfigurationError,
    provider_config_from_profile,
    resolve_conversation_provider,
)
from tests.conftest import register_second_user
from tests.test_chat import parse_sse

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
    client: httpx.AsyncClient,
    headers: dict,
    *,
    name: str,
    models: list[str],
    default_model: str | None = None,
) -> dict:
    response = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": name,
            "kind": "openai_compatible",
            "base_url": "https://provider.test/v1",
            "api_key": "sk-test-key-0000",
            "models": models,
            "default_model": default_model or models[0],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"name": "Project", "preset_key": "personal_assistant"}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def create_conversation(client: httpx.AsyncClient, headers: dict, **payload) -> dict:
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_factory_uses_provider_config_and_keeps_global_default() -> None:
    settings = Settings(ai_provider="mock")

    openai = create_provider(
        settings,
        ProviderConfig(
            kind="openai_compatible",
            base_url="https://proxy.test/v1",
            api_key="key",
            models=["m"],
            default_model="m",
            prices={},
        ),
    )
    assert isinstance(openai, OpenAICompatibleProvider)

    mock = create_provider(
        settings,
        ProviderConfig(
            kind="mock",
            base_url=None,
            api_key=None,
            models=["m"],
            default_model="m",
            prices={},
        ),
    )
    assert isinstance(mock, MockProvider)

    assert isinstance(create_provider(settings), MockProvider)


async def test_models_endpoint_is_scoped_to_owned_profile(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(
        client,
        owner["headers"],
        name="Scoped",
        models=["scoped-a", "scoped-b"],
        default_model="scoped-b",
    )

    scoped = await client.get(
        f"/api/v1/models?provider_profile_id={profile['id']}", headers=owner["headers"]
    )
    assert scoped.status_code == 200
    body = scoped.json()
    assert body["provider"] == "openai_compatible"
    assert body["default_model"] == "scoped-b"
    assert [item["id"] for item in body["models"]] == ["scoped-a", "scoped-b"]

    global_models = await client.get("/api/v1/models", headers=owner["headers"])
    assert global_models.json()["default_model"] == app.state.settings.default_model
    assert [item["id"] for item in global_models.json()["models"]] == app.state.settings.model_list

    other = await register_second_user(client)
    foreign = await client.get(
        f"/api/v1/models?provider_profile_id={profile['id']}", headers=other["headers"]
    )
    assert foreign.status_code == 404


async def test_project_selection_and_conversation_snapshot(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    first = await create_profile(
        client, owner["headers"], name="First", models=["model-a", "model-a2"]
    )
    second = await create_profile(client, owner["headers"], name="Second", models=["model-b"])

    project = await create_project(client, owner["headers"], provider_profile_id=first["id"])
    assert project["provider_profile_id"] == first["id"]
    assert project["provider"]["id"] == first["id"]

    old_chat = await create_conversation(client, owner["headers"], project_id=project["id"])
    assert old_chat["provider_profile_id"] == first["id"]
    assert old_chat["model"] == "model-a"

    explicit = await create_conversation(
        client,
        owner["headers"],
        project_id=project["id"],
        model="model-a2",
    )
    assert explicit["provider_profile_id"] == first["id"]
    assert explicit["model"] == "model-a2"

    changed = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"provider_profile_id": second["id"]},
        headers=owner["headers"],
    )
    assert changed.status_code == 200
    assert changed.json()["provider_profile_id"] == second["id"]

    # Changing the project provider must not rewrite the snapshot of old chats.
    old_refetched = await client.get(
        f"/api/v1/conversations/{old_chat['id']}", headers=owner["headers"]
    )
    assert old_refetched.json()["provider_profile_id"] == first["id"]

    new_chat = await create_conversation(client, owner["headers"], project_id=project["id"])
    assert new_chat["provider_profile_id"] == second["id"]
    assert new_chat["model"] == "model-b"

    listed = await client.get("/api/v1/projects", headers=owner["headers"])
    assert listed.json()["items"][0]["provider_profile_id"] == second["id"]


async def test_model_outside_profile_is_rejected(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Narrow", models=["only-a"])
    project = await create_project(client, owner["headers"], provider_profile_id=profile["id"])

    rejected_create = await client.post(
        "/api/v1/conversations",
        json={"project_id": project["id"], "model": "test-model"},
        headers=owner["headers"],
    )
    assert rejected_create.status_code == 409

    conversation = await create_conversation(client, owner["headers"], project_id=project["id"])
    rejected_patch = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"model": "test-model"},
        headers=owner["headers"],
    )
    assert rejected_patch.status_code == 409

    rejected_stream = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello", "model": "test-model"},
        headers=owner["headers"],
    )
    assert rejected_stream.status_code == 409


async def test_project_rejects_foreign_profile(client: httpx.AsyncClient, owner: dict, app) -> None:
    other = await register_second_user(client)
    foreign = await create_profile(
        client, other["headers"], name="Foreign", models=["foreign-model"]
    )

    rejected_create = await client.post(
        "/api/v1/projects",
        json={
            "name": "Bad",
            "preset_key": "personal_assistant",
            "provider_profile_id": foreign["id"],
        },
        headers=owner["headers"],
    )
    assert rejected_create.status_code == 404

    project = await create_project(client, owner["headers"])
    rejected_patch = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"provider_profile_id": foreign["id"]},
        headers=owner["headers"],
    )
    assert rejected_patch.status_code == 404


async def test_disabled_profile_falls_back_and_does_not_break_chats(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Toggle", models=["model-a"])
    project = await create_project(client, owner["headers"], provider_profile_id=profile["id"])
    old_chat = await create_conversation(client, owner["headers"], project_id=project["id"])
    assert old_chat["provider_profile_id"] == profile["id"]

    disabled = await client.patch(
        f"/api/v1/provider-profiles/{profile['id']}",
        json={"enabled": False},
        headers=owner["headers"],
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    # The project still shows the configured profile, but it no longer resolves.
    detail = await client.get(f"/api/v1/projects/{project['id']}", headers=owner["headers"])
    assert detail.json()["provider_profile_id"] == profile["id"]
    assert detail.json()["provider"]["enabled"] is False

    new_chat = await create_conversation(client, owner["headers"], project_id=project["id"])
    assert new_chat["provider_profile_id"] is None
    assert new_chat["model"] == app.state.settings.default_model

    streamed = await client.post(
        f"/api/v1/conversations/{old_chat['id']}/messages/stream",
        json={"content": "still works"},
        headers=owner["headers"],
    )
    assert streamed.status_code == 200
    events = parse_sse(streamed.text)
    assert events[-1][0] == "done"


async def test_disabled_profile_cannot_be_attached_to_a_project(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_profile(client, owner["headers"], name="Off", models=["model-a"])
    disabled = await client.patch(
        f"/api/v1/provider-profiles/{profile['id']}",
        json={"enabled": False},
        headers=owner["headers"],
    )
    assert disabled.status_code == 200

    create = await client.post(
        "/api/v1/projects",
        json={
            "name": "Blocked",
            "preset_key": "personal_assistant",
            "provider_profile_id": profile["id"],
        },
        headers=owner["headers"],
    )
    assert create.status_code == 422

    project = await create_project(client, owner["headers"])
    attach = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert attach.status_code == 422


async def test_deleted_profile_falls_back_and_clears_links(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Doomed", models=["model-a"])
    project = await create_project(client, owner["headers"], provider_profile_id=profile["id"])
    conversation = await create_conversation(client, owner["headers"], project_id=project["id"])

    deleted = await client.delete(
        f"/api/v1/provider-profiles/{profile['id']}", headers=owner["headers"]
    )
    assert deleted.status_code == 204

    project_after = await client.get(f"/api/v1/projects/{project['id']}", headers=owner["headers"])
    assert project_after.json()["provider_profile_id"] is None
    assert project_after.json()["provider"] is None

    chat_after = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert chat_after.json()["provider_profile_id"] is None

    streamed = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "fall back to the server provider"},
        headers=owner["headers"],
    )
    assert streamed.status_code == 200
    assert parse_sse(streamed.text)[-1][0] == "done"


async def test_conversation_provider_resolution_order(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    first = await create_profile(client, owner["headers"], name="First", models=["model-a"])
    second = await create_profile(client, owner["headers"], name="Second", models=["model-b"])
    project = await create_project(client, owner["headers"], provider_profile_id=first["id"])
    conversation_data = await create_conversation(
        client, owner["headers"], project_id=project["id"]
    )
    await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"provider_profile_id": second["id"]},
        headers=owner["headers"],
    )

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = await get_owned_conversation(
            session, user, uuid.UUID(conversation_data["id"])
        )

        resolved = await resolve_conversation_provider(
            session,
            app.state.settings,
            conversation,
            default_provider=SentinelProvider(),  # type: ignore[arg-type]
        )
        assert resolved.profile is not None
        assert str(resolved.profile.id) == first["id"]
        assert isinstance(resolved.provider, OpenAICompatibleProvider)

        first_profile = await session.get(ProviderProfile, uuid.UUID(first["id"]))
        second_profile = await session.get(ProviderProfile, uuid.UUID(second["id"]))
        assert first_profile is not None and second_profile is not None
        first_profile.enabled = False
        await session.commit()

        fallback_project = await resolve_conversation_provider(
            session,
            app.state.settings,
            conversation,
            default_provider=SentinelProvider(),  # type: ignore[arg-type]
        )
        assert fallback_project.profile is not None
        assert str(fallback_project.profile.id) == second["id"]

        second_profile = await session.get(ProviderProfile, uuid.UUID(second["id"]))
        assert second_profile is not None
        second_profile.enabled = False
        await session.commit()

        sentinel = SentinelProvider()
        global_fallback = await resolve_conversation_provider(
            session,
            app.state.settings,
            conversation,
            default_provider=sentinel,  # type: ignore[arg-type]
        )
        assert global_fallback.profile is None
        assert global_fallback.provider is sentinel


async def test_profile_proxy_url_is_decrypted_into_provider_config(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.settings.secrets_key = SecretStr(SECRETS_KEY)
    proxy = "http://synchro:secret@203.0.113.50:8445"
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "Proxied",
            "kind": "openai_compatible",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "sk-very-secret-0000",
            "proxy_url": proxy,
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text

    async with app.state.db.session_factory() as session:
        profile = await session.scalar(select(ProviderProfile))
        assert profile is not None
        config = provider_config_from_profile(app.state.settings, profile)
    assert config.proxy_url == proxy
    assert config.base_url == "https://openrouter.ai/api/v1"


async def test_decryption_failure_is_explicit(client: httpx.AsyncClient, owner: dict, app) -> None:
    app.state.settings.secrets_key = SecretStr(SECRETS_KEY)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "Encrypted",
            "kind": "openai_compatible",
            "base_url": "https://provider.test/v1",
            "api_key": "sk-very-secret-0000",
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    profile = created.json()

    project = await create_project(client, owner["headers"], provider_profile_id=profile["id"])
    conversation = await create_conversation(client, owner["headers"], project_id=project["id"])

    app.state.settings.secrets_key = SecretStr("different-secrets-key-32-characters!!")

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        loaded = await get_owned_conversation(session, user, uuid.UUID(conversation["id"]))
        try:
            await resolve_conversation_provider(
                session,
                app.state.settings,
                loaded,
                default_provider=SentinelProvider(),  # type: ignore[arg-type]
            )
        except ProviderConfigurationError as exc:
            assert "decrypt" in str(exc).lower() or "secrets_key" in str(exc).lower()
        else:  # pragma: no cover - the test fails loudly if resolution silently falls back
            raise AssertionError("resolution must not fall back on decryption failure")

    response = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages/stream",
        json={"content": "hello"},
        headers=owner["headers"],
    )
    assert response.status_code == 422
    assert "key" in response.json()["detail"].lower()


async def test_mock_profile_works_without_master_key(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    # The mock provider is internal-only now: the API schema rejects `mock`
    # profiles, but a legacy/directly-created row still resolves and streams so
    # tests and dev tooling keep working without a master key or network. The
    # conversation is created directly (not via the API) because serializing a
    # mock-kind row through ProviderProfileRead is no longer allowed.
    app.state.settings.secrets_key = None
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        profile = ProviderProfile(
            user_id=user.id,
            name="Local",
            kind="mock",
            base_url=None,
            api_key_encrypted=None,
            models=["mock-model"],
            default_model="mock-model",
            enabled=True,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        conversation = Conversation(
            user_id=user.id,
            provider_profile_id=profile.id,
            model="mock-model",
            title="New chat",
        )
        session.add(conversation)
        await session.commit()
        conversation_id = str(conversation.id)

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "hello local"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    events = parse_sse(response.text)
    assert events[-1][0] == "done"
    assert "".join(data["text"] for name, data in events if name == "delta")


async def test_conversation_read_includes_profile_id(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    profile = await create_profile(client, owner["headers"], name="Visible", models=["model-a"])
    project = await create_project(client, owner["headers"], provider_profile_id=profile["id"])
    conversation = await create_conversation(client, owner["headers"], project_id=project["id"])

    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert listed.json()["items"][0]["provider_profile_id"] == conversation["provider_profile_id"]

    hub_chat = await create_conversation(client, owner["headers"], model="test-model")
    assert hub_chat["provider_profile_id"] is None


async def test_create_standalone_chat_snapshots_profile(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_profile(
        client,
        owner["headers"],
        name="Standalone",
        models=["model-a", "model-b"],
        default_model="model-b",
    )

    response = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["provider_profile_id"] == profile["id"]
    assert body["project_id"] is None
    assert body["model"] == "model-b"

    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert listed.json()["items"][0]["provider_profile_id"] == profile["id"]


async def test_thematic_chat_can_select_profile(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_profile(client, owner["headers"], name="Thematic", models=["model-a"])

    response = await client.post(
        "/api/v1/conversations",
        json={"preset_key": "personal_assistant", "provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["preset_key"] == "personal_assistant"
    assert body["provider_profile_id"] == profile["id"]
    assert body["model"] == "model-a"


async def test_project_chat_uses_payload_profile(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_profile(client, owner["headers"], name="Standalone", models=["model-a"])
    project = await create_project(client, owner["headers"])

    # A project is a folder; the chat keeps its own (payload) provider snapshot.
    response = await client.post(
        "/api/v1/conversations",
        json={"project_id": project["id"], "provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    assert body["provider_profile_id"] == profile["id"]
    assert body["model"] == "model-a"


async def test_create_with_foreign_profile_is_rejected(
    client: httpx.AsyncClient, owner: dict
) -> None:
    other = await register_second_user(client)
    foreign = await create_profile(
        client, other["headers"], name="Foreign", models=["foreign-model"]
    )

    response = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": foreign["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_create_with_disabled_profile_is_rejected(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_profile(client, owner["headers"], name="Off", models=["model-a"])
    disabled = await client.patch(
        f"/api/v1/provider-profiles/{profile['id']}",
        json={"enabled": False},
        headers=owner["headers"],
    )
    assert disabled.status_code == 200

    response = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_patch_switches_profile_and_resets_model(
    client: httpx.AsyncClient, owner: dict
) -> None:
    first = await create_profile(client, owner["headers"], name="First", models=["model-a"])
    second = await create_profile(
        client, owner["headers"], name="Second", models=["model-b"], default_model="model-b"
    )
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=first["id"]
    )
    assert conversation["model"] == "model-a"

    response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": second["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider_profile_id"] == second["id"]
    # The old model is not part of the new profile, so it falls back to the default.
    assert body["model"] == "model-b"


async def test_patch_rejects_model_outside_new_profile(
    client: httpx.AsyncClient, owner: dict
) -> None:
    first = await create_profile(client, owner["headers"], name="First", models=["model-a"])
    second = await create_profile(client, owner["headers"], name="Second", models=["model-b"])
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=first["id"]
    )

    response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": second["id"], "model": "model-a"},
        headers=owner["headers"],
    )
    assert response.status_code == 409


async def test_patch_clears_profile_to_global_provider(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_profile(client, owner["headers"], name="Clear", models=["model-a"])
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=profile["id"]
    )

    response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": None},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["provider_profile_id"] is None


async def test_patch_project_chat_rejects_profile(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_profile(client, owner["headers"], name="Standalone", models=["model-a"])
    project = await create_project(client, owner["headers"])
    conversation = await create_conversation(client, owner["headers"], project_id=project["id"])

    response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_patch_rejects_unavailable_profile(client: httpx.AsyncClient, owner: dict) -> None:
    own = await create_profile(client, owner["headers"], name="Own", models=["model-a"])
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=own["id"]
    )

    other = await register_second_user(client)
    foreign = await create_profile(
        client, other["headers"], name="Foreign", models=["foreign-model"]
    )
    foreign_response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": foreign["id"]},
        headers=owner["headers"],
    )
    assert foreign_response.status_code == 422

    disabled = await create_profile(client, owner["headers"], name="Disabled", models=["model-d"])
    turned_off = await client.patch(
        f"/api/v1/provider-profiles/{disabled['id']}",
        json={"enabled": False},
        headers=owner["headers"],
    )
    assert turned_off.status_code == 200
    disabled_response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"provider_profile_id": disabled["id"]},
        headers=owner["headers"],
    )
    assert disabled_response.status_code == 422


async def test_patch_project_change_ignores_profile(client: httpx.AsyncClient, owner: dict) -> None:
    standalone = await create_profile(
        client, owner["headers"], name="Standalone", models=["model-a"]
    )
    project_profile = await create_profile(
        client, owner["headers"], name="Project", models=["model-p"]
    )
    project = await create_project(
        client, owner["headers"], provider_profile_id=project_profile["id"]
    )
    conversation = await create_conversation(
        client, owner["headers"], provider_profile_id=standalone["id"]
    )

    response = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"project_id": project["id"], "provider_profile_id": standalone["id"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == project["id"]
    # The project re-derives the provider; the explicit profile is ignored.
    assert body["provider_profile_id"] == project_profile["id"]
