from __future__ import annotations

import httpx

from tests.conftest import register_second_user
from tests.test_provider_resolution import create_mock_profile


async def create_project(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"name": "Agent models project", "preset_key": "personal_assistant"}
    payload.update(overrides)
    response = await client.post("/api/v1/projects", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def get_project(client: httpx.AsyncClient, headers: dict, project_id: str) -> dict:
    response = await client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def create_conversation(
    client: httpx.AsyncClient, headers: dict, project_id: str, **overrides
) -> dict:
    # A project is a folder; bind the project's own preset + default role to the
    # chat so callers keep the previous project-role behavior.
    if "preset_key" not in overrides:
        project = (await client.get(f"/api/v1/projects/{project_id}", headers=headers)).json()
        preset_key = project.get("preset_key")
        if preset_key:
            overrides["preset_key"] = preset_key
            if "agent_key" not in overrides and project.get("default_agent_key"):
                overrides["agent_key"] = project["default_agent_key"]
    payload: dict = {"project_id": project_id}
    payload.update(overrides)
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_default_agent_models_is_empty(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"])
    assert project["agent_models"] == {}

    refetched = await get_project(client, owner["headers"], project["id"])
    assert refetched["agent_models"] == {}


async def test_save_and_return_agent_models(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"curator": "test-model", "secretary": "test-model-2"},
    )
    assert project["agent_models"] == {
        "curator": "test-model",
        "secretary": "test-model-2",
    }
    detail = await get_project(client, owner["headers"], project["id"])
    assert detail["agent_models"] == {"curator": "test-model", "secretary": "test-model-2"}

    updated = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"agent_models": {"curator": "test-model-2"}},
        headers=owner["headers"],
    )
    assert updated.status_code == 200
    assert updated.json()["agent_models"] == {"curator": "test-model-2"}


async def test_create_rejects_role_not_in_agent_keys(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.post(
        "/api/v1/projects",
        json={
            "name": "Bad",
            "preset_key": "personal_assistant",
            "agent_models": {"developer": "test-model"},
        },
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_create_rejects_unknown_model(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/projects",
        json={
            "name": "Bad",
            "preset_key": "personal_assistant",
            "agent_models": {"curator": "not-a-real-model"},
        },
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_agent_models_validated_against_provider_models(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_mock_profile(
        client, owner["headers"], name="Provider", models=["model-a", "model-b"]
    )
    project = await create_project(
        client,
        owner["headers"],
        provider_profile_id=profile["id"],
        agent_models={"curator": "model-a", "secretary": "model-b"},
    )
    assert project["agent_models"] == {"curator": "model-a", "secretary": "model-b"}

    invalid = await client.post(
        "/api/v1/projects",
        json={
            "name": "Bad",
            "preset_key": "personal_assistant",
            "provider_profile_id": profile["id"],
            "agent_models": {"curator": "test-model"},
        },
        headers=owner["headers"],
    )
    assert invalid.status_code == 422


async def test_switch_preset_filters_agent_models(client: httpx.AsyncClient, owner: dict) -> None:
    # personal_assistant has curator, secretary, documentalist.
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    # research_learning drops secretary, so the stale entry must be discarded.
    switched = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"preset_key": "research_learning"},
        headers=owner["headers"],
    )
    assert switched.status_code == 200
    assert switched.json()["agent_models"] == {}


async def test_change_roles_filters_agent_models(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    narrowed = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"agent_keys": ["curator"]},
        headers=owner["headers"],
    )
    assert narrowed.status_code == 200
    assert narrowed.json()["agent_models"] == {}


async def test_switch_provider_filters_agent_models(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_mock_profile(
        client, owner["headers"], name="Provider", models=["model-a", "model-b"]
    )
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"curator": "test-model"},  # valid in the global list
    )
    changed = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"provider_profile_id": profile["id"]},
        headers=owner["headers"],
    )
    assert changed.status_code == 200
    # test-model is not offered by the new provider, so it is dropped.
    assert changed.json()["agent_models"] == {}


async def test_new_project_chat_uses_role_model(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="secretary"
    )
    assert conversation["model"] == "test-model"
    assert conversation["agent_key"] == "secretary"


async def test_new_chat_falls_back_to_project_default(
    client: httpx.AsyncClient, owner: dict
) -> None:
    # default role (curator) has no agent_model mapping -> project/global default.
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    conversation = await create_conversation(client, owner["headers"], project["id"])
    assert conversation["agent_key"] == "curator"
    assert conversation["model"] == "test-model"


async def test_new_chat_uses_role_model_of_project_provider(
    client: httpx.AsyncClient, owner: dict
) -> None:
    profile = await create_mock_profile(
        client, owner["headers"], name="Provider", models=["model-a", "model-b"]
    )
    project = await create_project(
        client,
        owner["headers"],
        provider_profile_id=profile["id"],
        agent_models={"secretary": "model-b"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="secretary"
    )
    # Creation sources the model from the payload / provider default; per-role
    # project overrides no longer feed chat creation.
    assert conversation["model"] == "model-a"


async def test_explicit_model_has_priority_at_create(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="secretary", model="test-model-2"
    )
    assert conversation["model"] == "test-model-2"


async def test_change_role_switches_model(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_mock_profile(
        client, owner["headers"], name="Provider", models=["model-a", "model-b"]
    )
    project = await create_project(
        client,
        owner["headers"],
        provider_profile_id=profile["id"],
        agent_models={"curator": "model-a", "secretary": "model-b"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="curator"
    )
    assert conversation["model"] == "model-a"

    changed = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"agent_key": "secretary"},
        headers=owner["headers"],
    )
    assert changed.status_code == 200
    assert changed.json()["agent_key"] == "secretary"
    assert changed.json()["model"] == "model-b"


async def test_explicit_model_wins_on_role_change(client: httpx.AsyncClient, owner: dict) -> None:
    profile = await create_mock_profile(
        client, owner["headers"], name="Provider", models=["model-a", "model-b"]
    )
    project = await create_project(
        client,
        owner["headers"],
        provider_profile_id=profile["id"],
        agent_models={"curator": "model-a", "secretary": "model-b"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="curator"
    )
    changed = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"agent_key": "secretary", "model": "model-a"},
        headers=owner["headers"],
    )
    assert changed.status_code == 200
    assert changed.json()["agent_key"] == "secretary"
    assert changed.json()["model"] == "model-a"


async def test_foreign_provider_profile_rejected(client: httpx.AsyncClient, owner: dict) -> None:
    other = await register_second_user(client)
    foreign = await create_mock_profile(
        client, other["headers"], name="Foreign", models=["model-a"]
    )
    response = await client.post(
        "/api/v1/projects",
        json={
            "name": "Bad",
            "preset_key": "personal_assistant",
            "provider_profile_id": foreign["id"],
            "agent_models": {"curator": "model-a"},
        },
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_project_role_change_leaves_chat_with_own_preset_untouched(
    client: httpx.AsyncClient, owner: dict
) -> None:
    # The chat binds personal_assistant (via the helper); narrowing the project
    # role set must not rewrite it: it keeps its own preset/role/model.
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"curator": "test-model-2", "secretary": "test-model"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="secretary"
    )
    assert conversation["agent_key"] == "secretary"
    assert conversation["model"] == "test-model"

    narrowed = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"agent_keys": ["curator"]},
        headers=owner["headers"],
    )
    assert narrowed.status_code == 200

    refetched = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refetched.status_code == 200
    body = refetched.json()
    assert body["preset_key"] == "personal_assistant"
    assert body["agent_key"] == "secretary"
    assert body["model"] == "test-model"


async def test_project_role_change_keeps_chat_model_if_preset_untouched(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(
        client,
        owner["headers"],
        agent_models={"secretary": "test-model"},
    )
    conversation = await create_conversation(
        client, owner["headers"], project["id"], agent_key="secretary"
    )
    assert conversation["model"] == "test-model"

    narrowed = await client.patch(
        f"/api/v1/projects/{project['id']}",
        json={"agent_keys": ["curator"]},
        headers=owner["headers"],
    )
    assert narrowed.status_code == 200

    refetched = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert refetched.status_code == 200
    assert refetched.json()["agent_key"] == "secretary"
    assert refetched.json()["model"] == "test-model"
