from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.models.user import User
from app.schemas.provider_profiles import ModelDiscoveryRequest
from app.services.errors import NotFoundError, SecretsUnavailableError, ValidationError
from app.services.provider_models import (
    MAX_DISCOVERED_MODELS,
    _extract_model_ids,
    discover_models,
)
from tests.conftest import register_second_user

SECRETS_KEY = "provider-secrets-key-at-least-32-characters"
API_KEY = "sk-super-secret-1234"


def enable_secrets(app: Any) -> None:
    app.state.settings.secrets_key = SecretStr(SECRETS_KEY)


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


async def run_discovery(
    app: Any,
    user_id: str,
    payload: ModelDiscoveryRequest,
    transport: httpx.AsyncBaseTransport,
):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(user_id))
        assert user is not None
        return await discover_models(
            session,
            app.state.settings,
            user,
            payload,
            transport=transport,
        )


async def test_discovery_sorts_dedupes_and_sends_bearer(app, owner) -> None:
    seen: list[httpx.Request] = []
    transport = json_transport(
        {
            "object": "list",
            "data": [
                {"id": "gpt-4o"},
                {"id": "claude-3-5-sonnet"},
                {"id": "gpt-4o"},
            ],
        },
        seen=seen,
    )

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(
            base_url="https://api.aitunnel.test/v1",
            api_key=API_KEY,
        ),
        transport,
    )

    assert result.models == ["claude-3-5-sonnet", "gpt-4o"]
    assert [item.provider for item in result.items] == [None, None]
    assert len(seen) == 1
    assert str(seen[0].url) == "https://api.aitunnel.test/v1/models"
    assert seen[0].headers["authorization"] == f"Bearer {API_KEY}"


async def test_discovery_merges_aitunnel_prices_and_providers(app, owner) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/public/aitunnel/models":
            return httpx.Response(
                200,
                json={
                    "chat": {
                        "gpt-4o": {
                            "provider": "openai",
                            "prompt_cost": 250,
                            "completion_cost": 2000,
                        },
                        "claude-sonnet": {
                            "provider": "anthropic",
                            "prompt_cost": 300.5,
                            "completion_cost": 1500,
                        },
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "gpt-4o", "owned_by": "preset"},
                    {"id": "claude-sonnet", "owned_by": "preset"},
                    {"id": "custom-model", "owned_by": "preset"},
                ]
            },
        )

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        httpx.MockTransport(handler),
    )

    by_id = {item.id: item for item in result.items}
    assert by_id["gpt-4o"].provider == "openai"
    assert by_id["gpt-4o"].input_price == 250
    assert by_id["gpt-4o"].output_price == 2000
    assert by_id["claude-sonnet"].provider == "anthropic"
    assert by_id["claude-sonnet"].input_price == 300.5
    assert by_id["custom-model"].provider == "preset"
    assert by_id["custom-model"].input_price is None
    assert len(seen) == 2
    assert str(seen[1].url) == "https://api.aitunnel.ru/public/aitunnel/models"
    assert "authorization" not in seen[1].headers


async def test_non_aitunnel_api_does_not_fetch_public_catalog(app, owner) -> None:
    seen: list[httpx.Request] = []
    transport = json_transport(
        {"data": [{"id": "model-a", "owned_by": "openai"}]},
        seen=seen,
    )
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.example.test/v1", api_key=API_KEY),
        transport,
    )
    assert result.models == ["model-a"]
    assert result.items[0].provider == "openai"
    assert len(seen) == 1


def test_discovery_accepts_models_and_plain_lists() -> None:
    assert _extract_model_ids({"models": ["b", "a", "a"]}) == ["a", "b"]
    assert _extract_model_ids(["b", {"name": "a"}]) == ["a", "b"]
    assert _extract_model_ids({"data": [{"model": "m"}]}) == ["m"]
    assert _extract_model_ids({"data": []}) == []
    assert _extract_model_ids({"unexpected": 1}) == []


def test_discovery_caps_the_list() -> None:
    payload = {"data": [{"id": f"model-{index}"} for index in range(MAX_DISCOVERED_MODELS + 50)]}
    assert len(_extract_model_ids(payload)) == MAX_DISCOVERED_MODELS


async def test_discovery_uses_saved_profile_key(app, client, owner) -> None:
    enable_secrets(app)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    profile_id = created.json()["id"]

    seen: list[httpx.Request] = []
    transport = json_transport({"data": [{"id": "model-a"}, {"id": "model-b"}]}, seen=seen)
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(profile_id=uuid.UUID(profile_id)),
        transport,
    )

    assert result.models == ["model-a", "model-b"]
    assert seen[0].headers["authorization"] == f"Bearer {API_KEY}"
    assert str(seen[0].url) == "https://api.aitunnel.test/v1/models"


async def test_discovery_rejects_foreign_and_missing_profiles(app, client, owner) -> None:
    enable_secrets(app)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    profile_id = created.json()["id"]
    second = await register_second_user(client)

    transport = json_transport({"data": [{"id": "model-a"}]})
    with pytest.raises(NotFoundError):
        await run_discovery(
            app,
            second["user"]["id"],
            ModelDiscoveryRequest(profile_id=uuid.UUID(profile_id)),
            transport,
        )
    with pytest.raises(NotFoundError):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(profile_id=uuid.uuid4(), api_key=API_KEY),
            transport,
        )


async def test_discovery_requires_url_and_key(app, owner) -> None:
    transport = json_transport({"data": [{"id": "model-a"}]})
    with pytest.raises(ValidationError, match="base_url"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(api_key=API_KEY),
            transport,
        )
    with pytest.raises(ValidationError, match="api_key"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(base_url="https://api.aitunnel.test/v1"),
            transport,
        )
    with pytest.raises(ValidationError, match="valid http"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(base_url="ftp://api.aitunnel.test/v1", api_key=API_KEY),
            transport,
        )


@pytest.mark.parametrize(
    ("status", "fragment"),
    [
        (401, "ключ"),
        (403, "ключ"),
        (404, "/v1"),
        (429, "ограничил"),
        (500, "недоступен"),
        (418, "HTTP 418"),
    ],
)
async def test_discovery_maps_http_errors(app, owner, status, fragment) -> None:
    with pytest.raises(ValidationError, match=fragment):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(base_url="https://api.aitunnel.test/v1", api_key=API_KEY),
            json_transport({"detail": "private upstream detail"}, status=status),
        )


async def test_discovery_rejects_invalid_and_empty_payloads(app, owner) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="not json"))
    with pytest.raises(ValidationError, match="не JSON"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(base_url="https://api.aitunnel.test/v1", api_key=API_KEY),
            transport,
        )
    with pytest.raises(ValidationError, match="не вернул"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(base_url="https://api.aitunnel.test/v1", api_key=API_KEY),
            json_transport({"data": []}),
        )


async def test_discovery_fails_without_secrets_key(app, client, owner) -> None:
    enable_secrets(app)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    app.state.settings.secrets_key = None

    with pytest.raises(SecretsUnavailableError):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(profile_id=uuid.UUID(created.json()["id"])),
            json_transport({"data": [{"id": "model-a"}]}),
        )


async def test_discovery_reports_undecryptable_saved_key(app, client, owner) -> None:
    enable_secrets(app)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    app.state.settings.secrets_key = SecretStr("another-secrets-key-32-characters!!")

    with pytest.raises(SecretsUnavailableError, match="cannot be decrypted"):
        await run_discovery(
            app,
            owner["user"]["id"],
            ModelDiscoveryRequest(profile_id=uuid.UUID(created.json()["id"])),
            json_transport({"data": [{"id": "model-a"}]}),
        )


async def test_discovery_route_requires_auth(client) -> None:
    response = await client.post(
        "/api/v1/provider-profiles/discover-models",
        json={"base_url": "https://api.aitunnel.test/v1", "api_key": API_KEY},
    )
    assert response.status_code == 401


async def test_discovery_route_validates_input(client, owner) -> None:
    response = await client.post(
        "/api/v1/provider-profiles/discover-models",
        json={},
        headers=owner["headers"],
    )
    assert response.status_code == 422
    assert "base_url" in response.text


async def test_discovery_unknown_profile_returns_404(client, owner) -> None:
    response = await client.post(
        "/api/v1/provider-profiles/discover-models",
        json={"profile_id": str(uuid.uuid4()), "api_key": API_KEY},
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_profile_model_providers_round_trip_and_filtering(app, client, owner) -> None:
    enable_secrets(app)
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.ru/v1",
            "api_key": API_KEY,
            "models": ["gpt-4o", "claude-sonnet"],
            "model_providers": {
                "gpt-4o": "openai",
                "claude-sonnet": "anthropic",
                "unknown": "ignored",
            },
            "default_model": "gpt-4o",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["model_providers"] == {
        "gpt-4o": "openai",
        "claude-sonnet": "anthropic",
    }
    profile_id = body["id"]

    updated = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={"models": ["claude-sonnet"], "default_model": "claude-sonnet"},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["model_providers"] == {"claude-sonnet": "anthropic"}

    cleared = await client.patch(
        f"/api/v1/provider-profiles/{profile_id}",
        json={"model_providers": {}},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["model_providers"] == {}
