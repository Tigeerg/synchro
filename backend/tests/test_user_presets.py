from __future__ import annotations

import json

import httpx
from sqlalchemy import select

from app.catalog.loader import get_preset
from app.models.user import User
from app.schemas.user_presets import USER_PRESET_PREFIX
from app.services.user_presets import resolve_preset_system_prompt


async def _create_user_role(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {
        "key": "myrole",
        "name": "My role",
        "system_prompt": "MY OWN ROLE PROMPT",
        "skills": ["get_current_time"],
    }
    payload.update(overrides)
    response = await client.post("/api/v1/user-roles", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _create_user_preset(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {
        "name": "My preset",
        "roles": [{"role_key": "curator"}],
    }
    payload.update(overrides)
    if overrides.get("base_preset_key") is not None and "roles" not in overrides:
        payload.pop("roles", None)
        payload.pop("name", None)
    response = await client.post("/api/v1/user-presets", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# --- Phase A: /presets must not leak base instructions ----------------------


async def test_presets_response_has_no_instructions(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/presets", headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    for item in items:
        assert "instructions" not in item
        assert {"key", "name", "description", "default_agent_keys"} <= set(item)


async def test_agents_response_has_no_system_prompt(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.get("/api/v1/agents", headers=owner["headers"])
    assert response.status_code == 200
    for agent in response.json()["items"]:
        assert "system_prompt" not in agent


# --- user roles CRUD ---------------------------------------------------------


async def test_user_role_create_list_patch_delete(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_user_role(client, owner["headers"])
    assert created["key"] == "myrole"
    assert created["name"] == "My role"
    assert created["system_prompt"] == "MY OWN ROLE PROMPT"
    assert created["skills"] == ["get_current_time"]

    listed = await client.get("/api/v1/user-roles", headers=owner["headers"])
    assert listed.status_code == 200
    assert any(item["id"] == created["id"] for item in listed.json()["items"])

    patched = await client.patch(
        f"/api/v1/user-roles/{created['id']}",
        json={"name": "Renamed", "skills": ["search_history"]},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["name"] == "Renamed"
    assert body["skills"] == ["search_history"]
    assert body["system_prompt"] == "MY OWN ROLE PROMPT"

    deleted = await client.delete(f"/api/v1/user-roles/{created['id']}", headers=owner["headers"])
    assert deleted.status_code == 204

    listed_after = await client.get("/api/v1/user-roles", headers=owner["headers"])
    assert all(item["id"] != created["id"] for item in listed_after.json()["items"])


async def test_user_role_duplicate_key_conflicts(client: httpx.AsyncClient, owner: dict) -> None:
    await _create_user_role(client, owner["headers"])
    second = await client.post(
        "/api/v1/user-roles",
        json={"key": "myrole", "name": "Other", "system_prompt": "X"},
        headers=owner["headers"],
    )
    assert second.status_code == 409


async def test_user_role_rejects_unknown_skill(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/user-roles",
        json={"key": "badrole", "name": "R", "system_prompt": "X", "skills": ["ghost_skill"]},
        headers=owner["headers"],
    )
    assert response.status_code == 422


# --- user presets CRUD -------------------------------------------------------


async def test_user_preset_crud(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_user_preset(client, owner["headers"])
    assert created["name"] == "My preset"
    assert created["base_preset_key"] is None
    assert created["roles"][0]["role_key"] == "curator"
    assert "instructions" not in created

    listed = await client.get("/api/v1/user-presets", headers=owner["headers"])
    assert listed.status_code == 200
    assert any(item["id"] == created["id"] for item in listed.json()["items"])

    patched = await client.patch(
        f"/api/v1/user-presets/{created['id']}",
        json={"name": "Renamed preset", "override_instructions": "Keep it brief."},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Renamed preset"
    assert patched.json()["override_instructions"] == "Keep it brief."

    deleted = await client.delete(f"/api/v1/user-presets/{created['id']}", headers=owner["headers"])
    assert deleted.status_code == 204
    gone = await client.get(f"/api/v1/user-presets/{created['id']}", headers=owner["headers"])
    assert gone.status_code == 404


async def test_duplicate_from_builtin_copies_roles_and_no_leak(
    client: httpx.AsyncClient, owner: dict
) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    response = await client.post(
        "/api/v1/user-presets",
        json={"base_preset_key": "personal_assistant"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["base_preset_key"] == "personal_assistant"
    assert body["name"] == base.name
    # Role keys copied as references only; no text content.
    assert [role["role_key"] for role in sorted(body["roles"], key=lambda r: r["position"])] == (
        list(base.default_agent_keys)
    )
    assert all(role.get("user_role_key") is None for role in body["roles"])
    # The base instructions and base role prompts are never serialized.
    assert "instructions" not in body
    assert base.instructions not in str(body)
    assert all("system_prompt" not in role for role in body["roles"])


# --- owner scoping -----------------------------------------------------------


async def test_user_preset_foreign_owner_404(client: httpx.AsyncClient, owner: dict) -> None:
    created = await _create_user_preset(client, owner["headers"])
    role = await _create_user_role(client, owner["headers"])

    second = await client.post(
        "/api/v1/auth/register",
        json={"email": "second2@example.com", "password": "correct-horse-battery-staple"},
    )
    assert second.status_code == 201
    other_headers = {"Authorization": f"Bearer {second.json()['tokens']['access_token']}"}

    assert (
        await client.get(f"/api/v1/user-presets/{created['id']}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/user-presets/{created['id']}", json={"name": "x"}, headers=other_headers
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/user-presets/{created['id']}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/user-roles/{role['id']}", headers=owner["headers"])
    ).status_code in (404, 405)  # no single-role GET; the point is no foreign access
    assert (
        await client.patch(
            f"/api/v1/user-roles/{role['id']}", json={"name": "x"}, headers=other_headers
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/user-roles/{role['id']}", headers=other_headers)
    ).status_code == 404


# --- limits ------------------------------------------------------------------


async def test_user_role_limit(client: httpx.AsyncClient, owner: dict, monkeypatch) -> None:
    monkeypatch.setattr("app.services.user_presets.MAX_USER_ROLES_PER_USER", 1)
    await _create_user_role(client, owner["headers"])
    second = await client.post(
        "/api/v1/user-roles",
        json={"key": "other", "name": "Other", "system_prompt": "X"},
        headers=owner["headers"],
    )
    assert second.status_code == 409


async def test_user_preset_limit(client: httpx.AsyncClient, owner: dict, monkeypatch) -> None:
    monkeypatch.setattr("app.services.user_presets.MAX_USER_PRESETS_PER_USER", 1)
    await _create_user_preset(client, owner["headers"])
    second = await client.post(
        "/api/v1/user-presets",
        json={"name": "Second", "roles": [{"role_key": "secretary"}]},
        headers=owner["headers"],
    )
    assert second.status_code == 409


async def test_user_preset_rejects_bad_role_and_skill(
    client: httpx.AsyncClient, owner: dict
) -> None:
    bad_role = await client.post(
        "/api/v1/user-presets",
        json={"name": "P", "roles": [{"role_key": "ghost_role"}]},
        headers=owner["headers"],
    )
    assert bad_role.status_code == 422

    bad_skill = await client.post(
        "/api/v1/user-presets",
        json={
            "name": "P",
            "roles": [{"role_key": "curator", "extra_skills": ["ghost_skill"]}],
        },
        headers=owner["headers"],
    )
    assert bad_skill.status_code == 422

    both_sources = await client.post(
        "/api/v1/user-presets",
        json={
            "name": "P",
            "roles": [{"role_key": "curator", "user_role_key": "nope"}],
        },
        headers=owner["headers"],
    )
    assert both_sources.status_code == 422

    # A user_role_key that is not owned is rejected too.
    unknown_own = await client.post(
        "/api/v1/user-presets",
        json={"name": "P", "roles": [{"user_role_key": "missing_own"}]},
        headers=owner["headers"],
    )
    assert unknown_own.status_code == 422


# --- server-side resolver ----------------------------------------------------


async def _owner_user(app) -> User:
    async with app.state.db.session_factory() as session:
        user = await session.scalar(select(User).where(User.email == "owner@example.com"))
        assert user is not None
        return user


async def test_resolver_builtin_returns_base_instructions(app, owner: dict) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    user = await _owner_user(app)
    async with app.state.db.session_factory() as session:
        resolved = await resolve_preset_system_prompt(session, user, "personal_assistant")
    assert resolved == base.instructions


async def test_resolver_builtin_missing_returns_none(app, owner: dict) -> None:
    user = await _owner_user(app)
    async with app.state.db.session_factory() as session:
        resolved = await resolve_preset_system_prompt(session, user, "does_not_exist")
    assert resolved is None


async def test_resolver_user_preset_appends_override(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    created = await _create_user_preset(
        client,
        owner["headers"],
        base_preset_key="personal_assistant",
        override_instructions="MY OVERRIDE LINE",
    )
    user = await _owner_user(app)
    async with app.state.db.session_factory() as session:
        resolved = await resolve_preset_system_prompt(
            session, user, f"{USER_PRESET_PREFIX}{created['id']}"
        )
    assert resolved is not None
    assert base.instructions in resolved
    assert "MY OVERRIDE LINE" in resolved
    assert "раскрывай" in resolved


async def test_resolver_user_preset_replace_instructions(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    created = await client.post(
        "/api/v1/user-presets",
        json={
            "base_preset_key": "personal_assistant",
            "override_instructions": "REPLACED PROMPT",
            "replace_instructions": True,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    user = await _owner_user(app)
    async with app.state.db.session_factory() as session:
        resolved = await resolve_preset_system_prompt(
            session, user, f"{USER_PRESET_PREFIX}{created.json()['id']}"
        )
    assert resolved is not None
    assert "REPLACED PROMPT" in resolved
    assert base.instructions not in resolved
    assert "раскрывай" in resolved


async def test_user_preset_chat_hides_own_role_prompt_and_skills(
    client: httpx.AsyncClient, owner: dict
) -> None:
    role = await _create_user_role(client, owner["headers"])
    preset = await _create_user_preset(
        client,
        owner["headers"],
        name="Own role preset",
        roles=[{"user_role_key": role["key"], "extra_skills": ["search_history"]}],
    )
    assert preset["roles"][0]["user_role_key"] == "myrole"

    conversation = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "preset_key": f"{USER_PRESET_PREFIX}{preset['id']}",
            "agent_key": "myrole",
        },
        headers=owner["headers"],
    )
    assert conversation.status_code == 201, conversation.text
    body = conversation.json()
    assert body["preset_key"] == f"{USER_PRESET_PREFIX}{preset['id']}"
    assert body["agent_key"] == "myrole"
    # The composed prompt (own role text + skills) is server-side only; the
    # serialized conversation must hide it entirely (Idea #16).
    assert body["system_prompt"] is None
    assert all(
        secret not in json.dumps(body)
        for secret in ("MY OWN ROLE PROMPT", "search_history", "get_current_time")
    )


async def test_user_preset_chat_never_leaks_base_or_override(
    client: httpx.AsyncClient, owner: dict
) -> None:
    base = get_preset("personal_assistant")
    assert base is not None
    preset = await _create_user_preset(
        client,
        owner["headers"],
        base_preset_key="personal_assistant",
        override_instructions="MY OVERRIDE LINE",
    )
    conversation = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "preset_key": f"{USER_PRESET_PREFIX}{preset['id']}",
        },
        headers=owner["headers"],
    )
    assert conversation.status_code == 201, conversation.text
    body = conversation.json()
    assert body["preset_key"] == f"{USER_PRESET_PREFIX}{preset['id']}"
    assert body["agent_key"] == base.default_agent_keys[0]
    # Server-side composition did happen, but the client must not see any part
    # of the composed prompt (base instructions, override, base role prompt).
    assert body["system_prompt"] is None
    serialized = json.dumps(body)
    assert base.instructions not in serialized
    assert "MY OVERRIDE LINE" not in serialized

    # The same is true through the list endpoint.
    listed = await client.get("/api/v1/conversations", headers=owner["headers"])
    assert listed.status_code == 200
    by_id = {item["id"]: item for item in listed.json()["items"]}
    listed_body = by_id[body["id"]]
    assert listed_body["system_prompt"] is None
    assert base.instructions not in json.dumps(listed_body)


async def test_user_preset_chat_rejects_role_outside_composition(
    client: httpx.AsyncClient, owner: dict
) -> None:
    preset = await _create_user_preset(client, owner["headers"])  # roles: [curator]
    response = await client.post(
        "/api/v1/conversations",
        json={
            "model": "test-model",
            "preset_key": f"{USER_PRESET_PREFIX}{preset['id']}",
            "agent_key": "developer",
        },
        headers=owner["headers"],
    )
    assert response.status_code == 422


async def test_user_preset_not_in_builtin_catalog(client: httpx.AsyncClient, owner: dict) -> None:
    # A user preset must never surface as a built-in preset, and its reference
    # format ("user:...") is not a valid built-in key.
    await _create_user_preset(client, owner["headers"])
    presets = await client.get("/api/v1/presets", headers=owner["headers"])
    assert presets.status_code == 200
    for item in presets.json()["items"]:
        assert "user:" not in item["key"]
