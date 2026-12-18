"""Auto model option persistence and /models capability (stage 9b, 1.103.0)."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.models.provider_profile import ProviderProfile
from app.services.routing import auto_model_allowed


def _settings(**overrides):
    from app.core.config import Settings

    base = {
        "environment": "test",
        "ai_provider": "mock",
        "default_model": "test-model",
        "available_models": "test-model,test-model-2",
    }
    base.update(overrides)
    return Settings(**base)


def _enable_routing(monkeypatch: pytest.MonkeyPatch, app) -> None:
    monkeypatch.setattr(app.state.settings, "auto_routing", True)
    monkeypatch.setattr(app.state.settings, "routing_cheap_model", "cheap-model")
    monkeypatch.setattr(app.state.settings, "routing_strong_model", "test-model-2")
    monkeypatch.setattr(app.state.settings, "routing_long_chars", 1500)


async def _add_profile(
    app,
    owner: dict,
    *,
    name: str,
    models: list[str],
    default_model: str,
) -> str:
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=uuid.UUID(owner["user"]["id"]),
            name=name,
            kind="openai_compatible",
            default_model=default_model,
            models=models,
            model_providers={},
            prices={},
            base_url="https://provider.test/v1",
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()
        return str(profile.id)


def test_auto_model_allowed_rules() -> None:
    disabled = _settings(auto_routing=False, routing_strong_model="strong")
    assert auto_model_allowed(disabled, ["cheap", "strong"]) is False

    enabled = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="strong",
    )
    assert auto_model_allowed(enabled, ["cheap", "strong"]) is True
    # A strong model must belong to the provided allowed set and never be "auto".
    assert auto_model_allowed(enabled, ["cheap", "auto"]) is False
    assert auto_model_allowed(enabled, ["cheap", "strong"], "strong") is True
    assert auto_model_allowed(enabled, ["auto"]) is False
    assert auto_model_allowed(enabled, []) is False
    assert auto_model_allowed(enabled, None) is True

    no_strong_setting = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="",
        default_model="",
        available_models="",
    )
    assert auto_model_allowed(no_strong_setting, None) is False
    assert auto_model_allowed(no_strong_setting, ["auto"]) is False
    assert auto_model_allowed(no_strong_setting, ["auto", "real"]) is False
    assert auto_model_allowed(no_strong_setting, ["auto", "real"], "real") is True


async def test_models_endpoint_reports_auto_routing(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    response = await client.get("/api/v1/models", headers=owner["headers"])
    assert response.status_code == 200
    assert response.json()["auto_routing"] is False

    _enable_routing(monkeypatch, app)
    enabled = await client.get("/api/v1/models", headers=owner["headers"])
    assert enabled.status_code == 200
    assert enabled.json()["auto_routing"] is True

    profile_id = await _add_profile(
        app,
        owner,
        name="Scope",
        models=["cheap-model", "strong-model"],
        default_model="strong-model",
    )
    monkeypatch.setattr(app.state.settings, "routing_strong_model", "strong-model")
    scoped = await client.get(
        f"/api/v1/models?provider_profile_id={profile_id}", headers=owner["headers"]
    )
    assert scoped.status_code == 200
    assert scoped.json()["auto_routing"] is True

    # A profile that only exposes "auto" has no valid concrete strong model.
    monkeypatch.setattr(app.state.settings, "routing_strong_model", "")
    auto_only = await _add_profile(
        app,
        owner,
        name="AutoOnly",
        models=["auto"],
        default_model="auto",
    )
    scoped_off = await client.get(
        f"/api/v1/models?provider_profile_id={auto_only}", headers=owner["headers"]
    )
    assert scoped_off.status_code == 200
    assert scoped_off.json()["auto_routing"] is False


async def test_create_and_patch_conversation_accept_auto_when_routing_enabled(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _enable_routing(monkeypatch, app)

    created = await client.post(
        "/api/v1/conversations", json={"model": "auto"}, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    assert created.json()["model"] == "auto"

    plain = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert plain.status_code == 201, plain.text

    patched = await client.patch(
        f"/api/v1/conversations/{plain.json()['id']}",
        json={"model": "auto"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["model"] == "auto"

    # The preference default can be "auto" as well while routing is enabled.
    pref = await client.patch(
        "/api/v1/auth/profile",
        headers=owner["headers"],
        json={"model_preferences": {"text": {"available": ["auto"], "default": "auto"}}},
    )
    assert pref.status_code == 200, pref.text
    preferred = await client.post("/api/v1/conversations", json={}, headers=owner["headers"])
    assert preferred.status_code == 201, preferred.text
    assert preferred.json()["model"] == "auto"


async def test_create_and_patch_reject_auto_when_routing_disabled(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    monkeypatch.setattr(app.state.settings, "auto_routing", False)

    created = await client.post(
        "/api/v1/conversations", json={"model": "auto"}, headers=owner["headers"]
    )
    assert created.status_code == 409, created.text

    plain = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert plain.status_code == 201, plain.text
    patched = await client.patch(
        f"/api/v1/conversations/{plain.json()['id']}",
        json={"model": "auto"},
        headers=owner["headers"],
    )
    assert patched.status_code == 409, patched.text


async def test_provider_change_keeps_auto_only_when_new_scope_allows_it(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _enable_routing(monkeypatch, app)
    monkeypatch.setattr(app.state.settings, "routing_strong_model", "strong-model")
    allowed_profile = await _add_profile(
        app,
        owner,
        name="Allowed",
        models=["cheap-model", "strong-model"],
        default_model="strong-model",
    )
    no_strong_profile = await _add_profile(
        app,
        owner,
        name="NoStrong",
        models=["cheap-model"],
        default_model="cheap-model",
    )
    created = await client.post(
        "/api/v1/conversations", json={"model": "auto"}, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    conversation_id = created.json()["id"]

    rejected = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"provider_profile_id": no_strong_profile, "model": "auto"},
        headers=owner["headers"],
    )
    assert rejected.status_code == 409, rejected.text

    kept = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"provider_profile_id": allowed_profile},
        headers=owner["headers"],
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["model"] == "auto"

    fallback = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"provider_profile_id": no_strong_profile},
        headers=owner["headers"],
    )
    assert fallback.status_code == 200, fallback.text
    assert fallback.json()["model"] == "cheap-model"
    assert fallback.json()["provider_profile_id"] == no_strong_profile

    # Explicitly switching back while routing is disabled is an error, just like
    # any other unavailable model.
    monkeypatch.setattr(app.state.settings, "auto_routing", False)
    rejected = await client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"provider_profile_id": allowed_profile, "model": "auto"},
        headers=owner["headers"],
    )
    assert rejected.status_code == 409, rejected.text
    assert (
        auto_model_allowed(
            app.state.settings,
            ["cheap-model", "strong-model"],
            "strong-model",
        )
        is False
    )
