from __future__ import annotations

import uuid

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.secrets import decrypt_secret
from app.models.platform_provider import PlatformProvider
from tests.conftest import register_second_user

SECRETS_KEY = "platform-secrets-key-at-least-32-characters"
API_KEY = "plat-sk-super-secret-1234"
ROTATED_KEY = "plat-rotated-secret-key-9999"
BASE = "/api/v1/admin/platform-providers"
DISCOVER = f"{BASE}/{{provider_id}}/discover-models"


def json_transport(
    payload: object,
    *,
    status: int = 200,
    seen: list[httpx.Request] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


def enable_secrets(app, key: str = SECRETS_KEY) -> None:
    app.state.settings.secrets_key = SecretStr(key)


def make_payload(**overrides) -> dict:
    payload = {
        "name": "AITunnel",
        "kind": "openai_compatible",
        "base_url": "https://api.aitunnel.test/v1",
        "api_key": API_KEY,
        "models": ["model-a", "model-b"],
        "default_model": "model-a",
        "enabled": True,
    }
    payload.update(overrides)
    return payload


async def create_provider(client: httpx.AsyncClient, headers: dict, **overrides) -> httpx.Response:
    return await client.post(BASE, json=make_payload(**overrides), headers=headers)


async def test_platform_providers_require_owner_auth(
    client: httpx.AsyncClient, owner: dict
) -> None:
    # Unauthenticated.
    assert (await client.get(BASE)).status_code == 401
    assert (await client.post(BASE, json=make_payload())).status_code == 401

    # Authenticated but not the owner -> owner-only 403 on all four endpoints.
    other = await register_second_user(client)
    h = other["headers"]
    assert (await client.get(BASE, headers=h)).status_code == 403
    assert (await client.post(BASE, json=make_payload(), headers=h)).status_code == 403
    pid = "00000000-0000-0000-0000-000000000000"
    assert (await client.patch(f"{BASE}/{pid}", json={"name": "X"}, headers=h)).status_code == 403
    assert (await client.delete(f"{BASE}/{pid}", headers=h)).status_code == 403


async def test_crud_roundtrip_key_encrypted_at_rest(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)

    created = await create_provider(client, owner["headers"], prices={"model-a": [10, 20]})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "AITunnel"
    assert body["kind"] == "openai_compatible"
    assert body["has_key"] is True
    assert body["api_key_hint"] == "1234"
    assert body["prices"] == {"model-a": [10.0, 20.0]}
    assert "api_key" not in body
    assert API_KEY not in created.text

    # At rest the key is encrypted, never the plaintext, and decryptable back.
    async with app.state.db.session_factory() as session:
        row = await session.scalar(select(PlatformProvider))
        assert row is not None
        assert row.api_key_encrypted
        assert row.api_key_encrypted != API_KEY
        assert API_KEY not in row.api_key_encrypted
        assert decrypt_secret(row.api_key_encrypted, SECRETS_KEY) == API_KEY
        assert row.api_key_hint == "1234"

    listed = await client.get(BASE, headers=owner["headers"])
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [item["id"] for item in items] == [body["id"]]
    assert all("api_key" not in item for item in items)
    assert API_KEY not in listed.text

    renamed = await client.patch(
        f"{BASE}/{body['id']}", json={"name": "Renamed"}, headers=owner["headers"]
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renamed"
    assert renamed.json()["has_key"] is True
    assert renamed.json()["api_key_hint"] == "1234"

    # Without api_key, the stored key is preserved.
    async with app.state.db.session_factory() as session:
        refreshed: PlatformProvider | None = await session.get(
            PlatformProvider, uuid.UUID(body["id"])
        )
        assert refreshed is not None
        assert refreshed.api_key_encrypted == row.api_key_encrypted

    # With a new api_key, it is re-encrypted.
    rotated = await client.patch(
        f"{BASE}/{body['id']}", json={"api_key": ROTATED_KEY}, headers=owner["headers"]
    )
    assert rotated.status_code == 200
    assert rotated.json()["api_key_hint"] == "9999"
    assert ROTATED_KEY not in rotated.text

    async with app.state.db.session_factory() as session:
        refreshed = await session.get(PlatformProvider, uuid.UUID(body["id"]))
        assert refreshed is not None
        assert refreshed.api_key_encrypted
        assert refreshed.api_key_encrypted != ROTATED_KEY
        assert ROTATED_KEY not in refreshed.api_key_encrypted
        assert decrypt_secret(refreshed.api_key_encrypted, SECRETS_KEY) == ROTATED_KEY
        assert refreshed.api_key_hint == "9999"

    # An explicit empty api_key keeps the existing key too.
    cleared = await client.patch(
        f"{BASE}/{body['id']}", json={"api_key": ""}, headers=owner["headers"]
    )
    assert cleared.status_code == 200
    assert cleared.json()["has_key"] is True
    assert cleared.json()["api_key_hint"] == "9999"

    deleted = await client.delete(f"{BASE}/{body['id']}", headers=owner["headers"])
    assert deleted.status_code == 204
    empty = await client.get(BASE, headers=owner["headers"])
    assert empty.json()["items"] == []


async def test_update_unknown_id_is_404(client: httpx.AsyncClient, owner: dict) -> None:
    pid = "00000000-0000-0000-0000-000000000000"
    enable_patch = await client.patch(f"{BASE}/{pid}", json={"name": "X"}, headers=owner["headers"])
    assert enable_patch.status_code == 404
    delete_patch = await client.delete(f"{BASE}/{pid}", headers=owner["headers"])
    assert delete_patch.status_code == 404


async def test_create_missing_master_key_blocked(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    app.state.settings.secrets_key = None
    response = await create_provider(client, owner["headers"])
    assert response.status_code == 503
    assert "SYNCHRO_SECRETS_KEY" in response.json()["detail"]
    assert API_KEY not in response.text


async def test_validation(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    cases = [
        {"base_url": None},
        {"base_url": "ftp://example.test"},
        {"name": "   "},
        {"api_key": ""},
        {"default_model": "not-in-list"},
    ]
    for overrides in cases:
        response = await create_provider(client, owner["headers"], **overrides)
        assert response.status_code == 422, (overrides, response.text)


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", BASE),
        ("post", BASE),
        ("patch", f"{BASE}/00000000-0000-0000-0000-000000000000"),
        ("delete", f"{BASE}/00000000-0000-0000-0000-000000000000"),
    ],
)
async def test_all_endpoints_require_owner(
    client: httpx.AsyncClient, owner: dict, method: str, path: str
) -> None:
    other = await register_second_user(client)
    response = await getattr(client, method)(path, headers=other["headers"])
    assert response.status_code == 403


async def test_category_models_roundtrip_dedup_and_defaults(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)

    # Create dedups/trims the per-category lists and persists the defaults.
    created = await create_provider(
        client,
        owner["headers"],
        image_models=["img-a", "img-a", " img-a ", "", "img-b"],
        video_models=["vid-a", "vid-b"],
        speech_models=["sp-a"],
        default_image_model="img-b",
        default_video_model="vid-b",
        default_audio_model=None,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["image_models"] == ["img-a", "img-b"]
    assert body["video_models"] == ["vid-a", "vid-b"]
    assert body["speech_models"] == ["sp-a"]
    assert body["default_image_model"] == "img-b"
    assert body["default_video_model"] == "vid-b"
    assert body["default_audio_model"] is None

    pid = body["id"]

    # Reading back (list + get) returns the same category fields.
    listed = await client.get(BASE, headers=owner["headers"])
    item = [i for i in listed.json()["items"] if i["id"] == pid][0]
    assert item["image_models"] == ["img-a", "img-b"]
    assert item["video_models"] == ["vid-a", "vid-b"]
    assert item["speech_models"] == ["sp-a"]
    assert item["default_image_model"] == "img-b"

    # Update of a subset leaves the omitted category fields unchanged.
    patched = await client.patch(
        f"{BASE}/{pid}",
        json={"default_image_model": "img-a"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200, patched.text
    pbody = patched.json()
    assert pbody["image_models"] == ["img-a", "img-b"]
    assert pbody["default_image_model"] == "img-a"
    # Omitted categories keep their prior values.
    assert pbody["video_models"] == ["vid-a", "vid-b"]
    assert pbody["speech_models"] == ["sp-a"]
    assert pbody["default_video_model"] == "vid-b"

    # Updating a category list retroactively validates its default.
    bad = await client.patch(
        f"{BASE}/{pid}",
        json={"image_models": ["img-x"], "default_image_model": "img-a"},
        headers=owner["headers"],
    )
    assert bad.status_code == 422, bad.text

    # A default not in its pool is rejected on create.
    rejected = await create_provider(
        client,
        owner["headers"],
        image_models=["img-a"],
        default_image_model="img-nope",
    )
    assert rejected.status_code == 422, rejected.text

    # Omitting category fields when creating defaults them to empty/None.
    plain = await create_provider(client, owner["headers"])
    assert plain.status_code == 201, plain.text
    pbody = plain.json()
    assert pbody["image_models"] == []
    assert pbody["video_models"] == []
    assert pbody["speech_models"] == []
    assert pbody["default_image_model"] is None
    assert pbody["default_video_model"] is None
    assert pbody["default_audio_model"] is None


async def test_discover_models_uses_stored_key(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    seen: list[httpx.Request] = []
    app.state.provider_models_transport = json_transport(
        {"data": [{"id": "gpt-4o"}, {"id": "claude-sonnet"}]},
        seen=seen,
    )

    created = await create_provider(client, owner["headers"])
    assert created.status_code == 201, created.text
    pid = created.json()["id"]

    response = await client.post(DISCOVER.format(provider_id=pid), headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["models"] == ["claude-sonnet", "gpt-4o"]

    # The key is never reflected in the response, and the discovery request
    # carried the decrypted stored key as an Authorization bearer token only.
    assert API_KEY not in response.text
    assert len(seen) == 1
    assert str(seen[0].url) == "https://api.aitunnel.test/v1/models"
    assert seen[0].headers["authorization"] == f"Bearer {API_KEY}"


async def test_discover_models_owner_only(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    created = await create_provider(client, owner["headers"])
    pid = created.json()["id"]

    # Unauthenticated -> 401.
    unauth = await client.post(DISCOVER.format(provider_id=pid))
    assert unauth.status_code == 401

    # Authenticated but not the owner -> 403.
    other = await register_second_user(client)
    forbidden = await client.post(DISCOVER.format(provider_id=pid), headers=other["headers"])
    assert forbidden.status_code == 403


async def test_discover_models_unknown_404(client: httpx.AsyncClient, owner: dict) -> None:
    pid = "00000000-0000-0000-0000-000000000000"
    response = await client.post(DISCOVER.format(provider_id=pid), headers=owner["headers"])
    assert response.status_code == 404


async def test_create_rejects_mock_kind(client: httpx.AsyncClient, owner: dict) -> None:
    # `mock` is internal/test-only: the platform provider schema rejects it.
    rejected = await create_provider(client, owner["headers"], kind="mock")
    assert rejected.status_code == 422, rejected.text
    assert API_KEY not in rejected.text


async def test_discover_models_missing_base_url_422(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    # An OpenAI-compatible platform provider requires a base URL at creation, so
    # an empty base URL is rejected up front (422 from the schema/service).
    rejected = await create_provider(client, owner["headers"], base_url="")
    assert rejected.status_code == 422, rejected.text
    assert "base_url" in rejected.text


async def test_discover_models_missing_key_422(client: httpx.AsyncClient, owner: dict, app) -> None:
    enable_secrets(app)
    created = await create_provider(client, owner["headers"])
    pid = created.json()["id"]

    # Simulate a provider with no stored key by clearing the encrypted copy.
    async with app.state.db.session_factory() as session:
        row = await session.get(PlatformProvider, uuid.UUID(pid))
        assert row is not None
        row.api_key_encrypted = None
        await session.commit()

    app.state.provider_models_transport = json_transport({"data": [{"id": "gpt-4o"}]})
    response = await client.post(DISCOVER.format(provider_id=pid), headers=owner["headers"])
    assert response.status_code == 422, response.text
    assert "api_key" in response.text
    assert API_KEY not in response.text
