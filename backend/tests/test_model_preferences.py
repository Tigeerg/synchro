from __future__ import annotations

import uuid

import httpx

from app.models.provider_profile import ProviderProfile


async def _add_profile(
    app,
    user_id,
    *,
    name: str,
    base_url: str | None,
    discovered_models: list[dict],
    models: list[str] | None = None,
    default_model: str = "chat-1",
) -> str:
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name=name,
            kind="openai_compatible",
            default_model=default_model,
            models=models or [default_model],
            model_providers={},
            prices={},
            base_url=base_url,
            discovered_models=discovered_models,
        )
        session.add(profile)
        await session.commit()
        return str(profile.id)


# --- PATCH /auth/profile persistence & sanitization ---------------------------


async def test_profile_persists_sanitized_model_preferences(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["m1", " ", "m1", "m2"], "default": "m1"},
                "images": {"available": ["img-a"], "default": "img-a"},
                "videos": {"available": [], "default": None},
                "unknown": {"available": ["x"], "default": "x"},
                "speech": "not-a-dict",
            }
        },
    )
    assert response.status_code == 200, response.text
    prefs = response.json()["model_preferences"]
    # Deduped, empty strings dropped, known categories only.
    assert prefs["text"] == {"available": ["m1", "m2"], "default": "m1"}
    assert prefs["images"] == {"available": ["img-a"], "default": "img-a"}
    assert prefs["videos"] == {"available": [], "default": None}
    # Unknown category dropped; malformed known category dropped entirely.
    assert "unknown" not in prefs
    assert "speech" not in prefs

    me = await client.get("/api/v1/auth/me", headers=owner["headers"])
    assert me.status_code == 200
    assert me.json()["model_preferences"]["text"] == {"available": ["m1", "m2"], "default": "m1"}


async def test_profile_bad_shapes_ignored_and_default_validated(
    client: httpx.AsyncClient, owner: dict
) -> None:
    big = [f"m{i}" for i in range(250)]
    response = await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": big, "default": "not-in-available"},
                "images": {"available": "not-a-list"},
                "speech": [],
            }
        },
    )
    assert response.status_code == 200, response.text
    prefs = response.json()["model_preferences"]
    # available capped at 200; default not in available -> null.
    assert len(prefs["text"]["available"]) == 200
    assert prefs["text"]["default"] is None
    # A known category with a dict value is kept with an empty list even when
    # its inner shape is malformed; a non-dict value is dropped entirely.
    assert prefs["images"] == {"available": [], "default": None}
    assert "speech" not in prefs


async def test_profile_clears_model_preferences_with_null(
    client: httpx.AsyncClient, owner: dict
) -> None:
    await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["m1"], "default": "m1"},
            }
        },
    )
    cleared = await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={"model_preferences": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["model_preferences"] == {}


# --- GET /catalog-models -------------------------------------------------------


async def test_catalog_models_requires_auth_and_invalid_category(
    client: httpx.AsyncClient,
) -> None:
    anon = await client.get("/api/v1/catalog-models", params={"category": "images"})
    assert anon.status_code == 401

    bad = await client.get(
        "/api/v1/catalog-models",
        params={"category": "music"},
        headers={"Authorization": "Bearer x"},
    )
    assert bad.status_code in (401, 422)


async def test_catalog_models_images_with_prices(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    async def fake_index(**kwargs) -> dict:
        return {
            "images": {
                "img-a": {"min_price_per_image": 0.30, "max_price_per_image": 0.30},
                "img-b": {"min_price_per_image": 0.10, "max_price_per_image": 0.10},
            }
        }

    monkeypatch.setattr("app.api.routes.catalog_models.fetch_aitunnel_catalog_index", fake_index)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="ait-images",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/catalog-models",
        params={"category": "images", "provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["category"] == "images"
    items = body["items"]
    # Cheapest first by price_from.
    assert [item["id"] for item in items] == ["img-b", "img-a"]
    assert items[0]["price_unit"] == "image"
    assert items[0]["price_from"] == 0.10
    assert items[0]["price_to"] == 0.10
    assert all(item["vision"] is False for item in items)


async def test_catalog_models_text_merges_catalog_and_discovered_with_vision(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    async def fake_index(**kwargs) -> dict:
        return {
            "chat": {
                "gpt-vision": {
                    "prompt_cost": 0.1,
                    "completion_cost": 0.2,
                    "modalities": {"input": ["text", "image"], "output": ["text"]},
                },
                "gpt-plain": {"prompt_cost": 0.5, "completion_cost": 1.0},
            }
        }

    monkeypatch.setattr("app.api.routes.catalog_models.fetch_aitunnel_catalog_index", fake_index)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="ait-chat",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[
            {"id": "disc-vision", "category": "chat", "inputs": ["text", "image"]},
        ],
    )
    response = await client.get(
        "/api/v1/catalog-models",
        params={"category": "text", "provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    by_id = {item["id"]: item for item in response.json()["items"]}
    # Chat prices in tokens; discovered chat model merged.
    assert by_id["gpt-vision"]["price_unit"] == "tokens"
    assert by_id["gpt-vision"]["price_from"] == 0.1
    assert by_id["gpt-plain"]["price_to"] == 1.0
    # vision from catalog hint and from discovered inputs.
    assert by_id["gpt-vision"]["vision"] is True
    assert by_id["gpt-plain"]["vision"] is False
    assert by_id["disc-vision"]["vision"] is True
    # No duplicate of an id that appears both in catalog and discovered.
    assert len(response.json()["items"]) == 3


async def test_catalog_models_non_aitunnel_uses_discovered_only(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    captured: dict = {}

    async def fake_index(**kwargs) -> dict:
        captured["called"] = True
        return {"images": {"img-x": {"min_price_per_image": 0.5}}}

    monkeypatch.setattr("app.api.routes.catalog_models.fetch_aitunnel_catalog_index", fake_index)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="other-provider",
        base_url="https://api.other.example/v1",
        discovered_models=[
            {"id": "disc-img", "category": "images", "price_from": 0.05, "price_to": 0.05},
        ],
    )
    response = await client.get(
        "/api/v1/catalog-models",
        params={"category": "images", "provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    # Non-AITunnel must not hit the public catalog.
    assert captured.get("called") is None
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == ["disc-img"]


async def test_catalog_models_empty_for_non_aitunnel_without_discovery(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    captures: list[str] = []

    async def fake_index(**kwargs) -> dict:
        captures.append("called")
        return {"images": {"img-x": {"min_price_per_image": 0.5}}}

    monkeypatch.setattr("app.api.routes.catalog_models.fetch_aitunnel_catalog_index", fake_index)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="no-discovery",
        base_url="https://api.other.example/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/catalog-models",
        params={"category": "images", "provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert captures == []
    assert response.json()["items"] == []


async def test_catalog_models_foreign_profile_returns_404(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    from tests.conftest import register_second_user

    second = await register_second_user(client)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="private",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/catalog-models",
        params={"category": "images", "provider_profile_id": profile_id},
        headers=second["headers"],
    )
    assert response.status_code == 404


# --- create_conversation defaults ---------------------------------------------


async def test_new_chat_uses_text_and_image_defaults(
    client: httpx.AsyncClient, owner: dict
) -> None:
    await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["test-model-2"], "default": "test-model-2"},
                "images": {"available": ["pref-img"], "default": "pref-img"},
            }
        },
    )
    response = await client.post("/api/v1/conversations", json={}, headers=owner["headers"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["model"] == "test-model-2"
    assert body["image_model"] == "pref-img"


async def test_explicit_model_wins_over_text_preference(
    client: httpx.AsyncClient, owner: dict
) -> None:
    await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["test-model-2"], "default": "test-model-2"},
            }
        },
    )
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model"},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["model"] == "test-model"


async def test_new_chat_uses_text_default_present_in_profile(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="prof",
        base_url="https://api.other.example/v1",
        models=["pref-text", "default-x"],
        default_model="default-x",
        discovered_models=[],
    )
    await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["pref-text"], "default": "pref-text"},
            }
        },
    )
    response = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["model"] == "pref-text"


async def test_new_chat_ignores_text_default_absent_from_profile(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="prof2",
        base_url="https://api.other.example/v1",
        models=["pref-text", "default-x"],
        default_model="default-x",
        discovered_models=[],
    )
    await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={
            "model_preferences": {
                "text": {"available": ["unavailable-model"], "default": "unavailable-model"},
            }
        },
    )
    response = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["model"] == "default-x"
