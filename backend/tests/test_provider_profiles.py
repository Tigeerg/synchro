from __future__ import annotations

import logging

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.secrets import (
    SecretDecryptionError,
    SecretsNotConfigured,
    decrypt_secret,
    encrypt_secret,
    secret_hint,
)
from app.models.provider_profile import ProviderProfile
from tests.conftest import register_second_user

SECRETS_KEY = "provider-secrets-key-at-least-32-characters"
API_KEY = "sk-super-secret-1234"
ROTATED_KEY = "rotated-secret-key-9999"


def test_secret_encryption_roundtrip_hint_and_failures() -> None:
    token = encrypt_secret(API_KEY, SECRETS_KEY)
    assert token != API_KEY
    assert API_KEY not in token
    assert decrypt_secret(token, SECRETS_KEY) == API_KEY
    assert secret_hint(API_KEY) == "1234"
    assert secret_hint("short") == ""
    assert secret_hint("12345678") == "5678"

    with pytest.raises(SecretDecryptionError):
        decrypt_secret(token, "different-secrets-key-32-characters!!")
    with pytest.raises(SecretDecryptionError):
        decrypt_secret("not-a-fernet-token", SECRETS_KEY)
    with pytest.raises(SecretsNotConfigured):
        encrypt_secret(API_KEY, None)
    with pytest.raises(SecretsNotConfigured):
        encrypt_secret(API_KEY, "too-short")
    with pytest.raises(SecretsNotConfigured):
        decrypt_secret(token, "too-short")


def enable_secrets(app, key: str = SECRETS_KEY) -> None:
    app.state.settings.secrets_key = SecretStr(key)


async def create_profile(client: httpx.AsyncClient, headers: dict, **overrides) -> httpx.Response:
    payload: dict = {
        "name": "AITunnel",
        "kind": "openai_compatible",
        "base_url": "https://api.aitunnel.test/v1",
        "api_key": API_KEY,
        "models": ["model-a", "model-b"],
        "default_model": "model-a",
    }
    payload.update(overrides)
    return await client.post("/api/v1/provider-profiles", json=payload, headers=headers)


async def test_provider_profiles_require_auth(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/provider-profiles")).status_code == 401
    assert (
        await client.post(
            "/api/v1/provider-profiles",
            json={
                "name": "X",
                "kind": "openai_compatible",
                "models": ["m"],
                "default_model": "m",
            },
        )
    ).status_code == 401


async def test_create_list_update_and_delete_masks_key(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)

    created = await create_profile(
        client,
        owner["headers"],
        prices={"model-a": [10, 20]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "AITunnel"
    assert body["kind"] == "openai_compatible"
    assert body["has_key"] is True
    assert body["api_key_hint"] == "1234"
    assert body["prices"] == {"model-a": [10.0, 20.0]}
    assert "api_key" not in body
    assert API_KEY not in created.text

    listed = await client.get("/api/v1/provider-profiles", headers=owner["headers"])
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]

    renamed = await client.patch(
        f"/api/v1/provider-profiles/{body['id']}",
        json={"name": "Renamed"},
        headers=owner["headers"],
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renamed"
    assert renamed.json()["has_key"] is True
    assert renamed.json()["api_key_hint"] == "1234"

    rotated = await client.patch(
        f"/api/v1/provider-profiles/{body['id']}",
        json={"api_key": ROTATED_KEY},
        headers=owner["headers"],
    )
    assert rotated.status_code == 200
    assert rotated.json()["api_key_hint"] == "9999"
    assert ROTATED_KEY not in rotated.text

    async with app.state.db.session_factory() as session:
        profile = await session.scalar(select(ProviderProfile))
        assert profile is not None
        assert profile.api_key_encrypted
        assert profile.api_key_encrypted != ROTATED_KEY
        assert ROTATED_KEY not in profile.api_key_encrypted
        assert profile.api_key_hint == "9999"

    deleted = await client.delete(
        f"/api/v1/provider-profiles/{body['id']}", headers=owner["headers"]
    )
    assert deleted.status_code == 204
    empty = await client.get("/api/v1/provider-profiles", headers=owner["headers"])
    assert empty.json()["items"] == []


PROXY_URL = "http://synchro:secret@203.0.113.50:8445"
PROXY_URL_2 = "http://u2:pass2@proxy2.test:9999"


async def test_proxy_url_roundtrip_keep_and_clear(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)

    created = await create_profile(client, owner["headers"], proxy_url=PROXY_URL)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["has_proxy"] is True
    assert body["proxy_url_hint"] == "8445"  # last four chars, like api_key_hint
    assert body.get("proxy_url") is None  # the URL itself is never returned
    assert PROXY_URL not in created.text

    async with app.state.db.session_factory() as session:
        profile = await session.scalar(select(ProviderProfile))
        assert profile is not None
        assert profile.proxy_url_encrypted
        assert profile.proxy_url_encrypted != PROXY_URL
        assert PROXY_URL not in profile.proxy_url_encrypted

    # Rotate the proxy URL.
    rotated = await client.patch(
        f"/api/v1/provider-profiles/{body['id']}",
        json={"proxy_url": PROXY_URL_2},
        headers=owner["headers"],
    )
    assert rotated.status_code == 200
    assert rotated.json()["has_proxy"] is True
    assert rotated.json()["proxy_url_hint"] == "9999"
    assert PROXY_URL_2 not in rotated.text

    # Omitting proxy_url keeps the stored one (unrelated patch).
    renamed = await client.patch(
        f"/api/v1/provider-profiles/{body['id']}",
        json={"name": "Renamed"},
        headers=owner["headers"],
    )
    assert renamed.status_code == 200
    assert renamed.json()["has_proxy"] is True
    assert renamed.json()["proxy_url_hint"] == "9999"

    # Empty string clears the proxy (unlike api_key, which cannot be cleared).
    cleared = await client.patch(
        f"/api/v1/provider-profiles/{body['id']}",
        json={"proxy_url": ""},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200
    assert cleared.json()["has_proxy"] is False
    assert cleared.json()["proxy_url_hint"] is None

    async with app.state.db.session_factory() as session:
        profile = await session.scalar(select(ProviderProfile))
        assert profile is not None
        assert profile.proxy_url_encrypted is None


async def test_key_is_never_logged(client: httpx.AsyncClient, owner: dict, app, caplog) -> None:
    enable_secrets(app)
    caplog.set_level(logging.DEBUG)
    response = await create_profile(client, owner["headers"])
    assert response.status_code == 201
    assert API_KEY not in caplog.text
    assert API_KEY not in response.text


async def test_foreign_profile_is_not_visible(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    profile = (await create_profile(client, owner["headers"])).json()
    other = await register_second_user(client)

    assert (
        await client.get(f"/api/v1/provider-profiles/{profile['id']}", headers=other["headers"])
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/provider-profiles/{profile['id']}",
            json={"name": "Hijacked"},
            headers=other["headers"],
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/provider-profiles/{profile['id']}", headers=other["headers"])
    ).status_code == 404
    assert (await client.get("/api/v1/provider-profiles", headers=other["headers"])).json()[
        "items"
    ] == []


async def test_duplicate_name_conflicts_per_user(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    assert (await create_profile(client, owner["headers"])).status_code == 201
    duplicate = await create_profile(client, owner["headers"], models=["other"])
    assert duplicate.status_code == 409

    other = await register_second_user(client)
    same_name_other_user = await create_profile(client, other["headers"])
    assert same_name_other_user.status_code == 201


@pytest.mark.parametrize(
    "overrides",
    [
        {"base_url": None},
        {"base_url": "ftp://example.test"},
        {"base_url": "https://"},
        {"models": []},
        {"default_model": "not-in-list"},
        {"api_key": None},
        {"prices": {"model-a": [1]}},
        {"prices": {"model-a": [-1, 2]}},
    ],
)
async def test_profile_validation(
    client: httpx.AsyncClient, owner: dict, app, overrides: dict
) -> None:
    enable_secrets(app)
    response = await create_profile(client, owner["headers"], **overrides)
    assert response.status_code == 422, response.text


async def test_missing_master_key_blocks_real_profile_and_mock_rejected(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.settings.secrets_key = None
    blocked = await create_profile(client, owner["headers"])
    assert blocked.status_code == 503
    assert "SYNCHRO_SECRETS_KEY" in blocked.json()["detail"]
    assert API_KEY not in blocked.text

    # `mock` is no longer a user-selectable kind: the schema rejects it even
    # though the internal provider still exists for tests/dev.
    rejected = await create_profile(
        client,
        owner["headers"],
        name="Demo",
        kind="mock",
        base_url=None,
        api_key=None,
        models=["mock-model"],
        default_model="mock-model",
    )
    assert rejected.status_code == 422

    app.state.settings.secrets_key = SecretStr("too-short")
    short_key = await create_profile(client, owner["headers"], name="Another")
    assert short_key.status_code == 503


async def test_clear_key_is_rejected(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    real = (await create_profile(client, owner["headers"])).json()

    blocked = await client.patch(
        f"/api/v1/provider-profiles/{real['id']}",
        json={"api_key": ""},
        headers=owner["headers"],
    )
    assert blocked.status_code == 422


async def test_patch_can_disable_and_enable(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    profile = (await create_profile(client, owner["headers"])).json()

    disabled = await client.patch(
        f"/api/v1/provider-profiles/{profile['id']}",
        json={"enabled": False},
        headers=owner["headers"],
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    enabled = await client.patch(
        f"/api/v1/provider-profiles/{profile['id']}",
        json={"enabled": True},
        headers=owner["headers"],
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True


async def test_update_missing_profile_is_404(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    missing = "00000000-0000-0000-0000-000000000000"
    response = await client.patch(
        f"/api/v1/provider-profiles/{missing}",
        json={"name": "Nope"},
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_model_context_windows_round_trip_and_filtering(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    created = await create_profile(
        client,
        owner["headers"],
        model_context_windows={
            "model-a": 200000,
            "model-b": 1_000_000,
            "model-c": -5,  # not in models -> ignored
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["model_context_windows"] == {"model-a": 200000, "model-b": 1_000_000}
    profile_id = body["id"]

    fetched = await client.get(f"/api/v1/provider-profiles/{profile_id}", headers=owner["headers"])
    assert fetched.status_code == 200
    assert fetched.json()["model_context_windows"] == {"model-a": 200000, "model-b": 1_000_000}

    updated = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={"model_context_windows": {"model-a": 131072}},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["model_context_windows"] == {"model-a": 131072}

    cleared = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={"model_context_windows": {}},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["model_context_windows"] == {}


async def test_model_context_windows_validation(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    bad_zero = await create_profile(client, owner["headers"], model_context_windows={"model-a": 0})
    assert bad_zero.status_code == 422, bad_zero.text
    bad_negative = await create_profile(
        client, owner["headers"], model_context_windows={"model-a": -1}
    )
    assert bad_negative.status_code == 422, bad_negative.text
    bad_type = await create_profile(
        client, owner["headers"], model_context_windows={"model-a": "many"}
    )
    assert bad_type.status_code == 422, bad_type.text


async def test_category_models_round_trip_and_update(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    # Step 2.6.12: per-category model lists are persisted on create, returned
    # by ProviderProfileRead (GET/PATCH), and applied on update.
    enable_secrets(app)
    created = await create_profile(
        client,
        owner["headers"],
        image_models=["img-a", "img-b", " img-b "],  # duplicates trimmed
        video_models=["vid-1"],
        speech_models=["speech-a"],
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["image_models"] == ["img-a", "img-b"]
    assert body["video_models"] == ["vid-1"]
    assert body["speech_models"] == ["speech-a"]
    profile_id = body["id"]

    fetched = await client.get(f"/api/v1/provider-profiles/{profile_id}", headers=owner["headers"])
    assert fetched.status_code == 200
    assert fetched.json()["image_models"] == ["img-a", "img-b"]
    assert fetched.json()["video_models"] == ["vid-1"]
    assert fetched.json()["speech_models"] == ["speech-a"]

    updated = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={"image_models": ["img-c"], "speech_models": []},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    # video_models untouched by the patch -> stays.
    assert updated_body["image_models"] == ["img-c"]
    assert updated_body["video_models"] == ["vid-1"]
    assert updated_body["speech_models"] == []


async def test_category_defaults_round_trip_and_persist(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    # Step 2.6.12: per-category DEFAULT model ids are persisted on create,
    # returned by ProviderProfileRead (GET/PATCH), and applied on update
    # (including clearing back to null).
    enable_secrets(app)
    created = await create_profile(
        client,
        owner["headers"],
        image_models=["img-a", "img-b"],
        video_models=["vid-1"],
        speech_models=["speech-a"],
        default_image_model="img-b",
        default_video_model="vid-1",
        default_audio_model="speech-a",
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["default_image_model"] == "img-b"
    assert body["default_video_model"] == "vid-1"
    assert body["default_audio_model"] == "speech-a"
    assert body["default_model"] == "model-a"
    profile_id = body["id"]

    fetched = await client.get(f"/api/v1/provider-profiles/{profile_id}", headers=owner["headers"])
    assert fetched.status_code == 200
    fetched_body = fetched.json()
    assert fetched_body["default_image_model"] == "img-b"
    assert fetched_body["default_video_model"] == "vid-1"
    assert fetched_body["default_audio_model"] == "speech-a"

    # Changing the pool alongside the default is applied.
    updated = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={
            "image_models": ["img-c", "img-b"],
            "default_image_model": "img-c",
            "default_audio_model": None,  # explicitly cleared
        },
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["default_image_model"] == "img-c"
    assert updated_body["default_video_model"] == "vid-1"  # untouched
    assert updated_body["default_audio_model"] is None


async def test_category_default_must_be_in_its_pool(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    created = await create_profile(
        client,
        owner["headers"],
        image_models=["img-a"],
        default_image_model="img-outside",
    )
    assert created.status_code == 422, created.text

    created_video = await create_profile(
        client,
        owner["headers"],
        video_models=["vid-1"],
        default_video_model="vid-outside",
    )
    assert created_video.status_code == 422, created_video.text
