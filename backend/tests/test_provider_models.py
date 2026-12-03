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


def aitunnel_transport(
    *,
    models: object,
    catalog: object,
    catalog_status: int = 200,
) -> httpx.MockTransport:
    """Serve the OpenAI-compatible /models list and the public RUB catalog."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/public/aitunnel/models":
            return httpx.Response(catalog_status, json=catalog)
        return httpx.Response(200, json=models)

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
    assert result.price_currency is None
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
    assert result.price_currency == "RUB"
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


async def test_discovery_labels_categories_and_per_unit_prices(app, owner) -> None:
    catalog = {
        "chat": {
            "chat-a": {"provider": "openai", "prompt_cost": 10, "completion_cost": 20},
        },
        "images": {
            "image-a": {
                "provider": "openai",
                "min_price_per_image": 1.5,
                "max_price_per_image": 9,
            },
        },
        "videos": {
            "video-a": {
                "provider": "google",
                "min_price_per_second": 2,
                "max_price_per_second": 4,
            },
        },
        "transcriptions": {
            "audio-a": {
                "provider": "openai",
                "min_price_per_minute": 0.5,
                "max_price_per_minute": 1.5,
            },
        },
        "speech": {"tts-a": {"provider": "openai", "symbols_cost": 3000}},
        "moderations": {"mod-a": {"provider": "openai", "free": True}},
    }
    model_ids = ["chat-a", "image-a", "video-a", "audio-a", "tts-a", "mod-a"]
    models = {"data": [{"id": model_id} for model_id in model_ids]}

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog=catalog),
    )
    by_id = {item.id: item for item in result.items}

    chat = by_id["chat-a"]
    assert chat.category == "chat" and chat.selectable is True
    assert chat.price_unit == "tokens"
    assert (chat.input_price, chat.output_price) == (10, 20)

    image = by_id["image-a"]
    assert image.category == "images" and image.selectable is False
    assert image.price_unit == "image"
    assert (image.price_from, image.price_to) == (1.5, 9)
    assert (image.input_price, image.output_price) == (None, None)

    video = by_id["video-a"]
    assert video.category == "videos" and video.selectable is False
    assert video.price_unit == "second"
    assert (video.price_from, video.price_to) == (2, 4)

    audio = by_id["audio-a"]
    assert audio.category == "transcriptions" and audio.selectable is False
    assert audio.price_unit == "minute"
    assert (audio.price_from, audio.price_to) == (0.5, 1.5)

    speech = by_id["tts-a"]
    assert speech.category == "speech" and speech.selectable is False
    assert speech.price_unit == "characters"
    assert (speech.price_from, speech.price_to) == (3000, 3000)

    moderation = by_id["mod-a"]
    assert moderation.category == "moderations" and moderation.selectable is False
    assert moderation.price_unit == "request"
    assert (moderation.price_from, moderation.price_to) == (0, 0)


async def test_discovery_uses_catalog_modalities_for_vision(app, owner) -> None:
    """Catalog ``modalities`` decides vision instead of id guessing."""
    app.state.settings.vision_models = []
    catalog = {
        "chat": {
            "deepseek-v4.1-flash": {
                "provider": "deepseek",
                "prompt_cost": 6,
                "completion_cost": 26,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
            },
            "mistral-nemo": {
                "provider": "mistral",
                "prompt_cost": 1,
                "completion_cost": 2,
                "modalities": {"input": ["text"], "output": ["text"]},
            },
            # Text-only per catalog even though the id looks multimodal: catalog wins.
            "fake-vision-model": {
                "provider": "x",
                "modalities": {"input": ["text"], "output": ["text"]},
            },
        }
    }
    models = {
        "data": [
            {"id": "deepseek-v4.1-flash"},
            {"id": "mistral-nemo"},
            {"id": "fake-vision-model"},
        ]
    }
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog=catalog),
    )
    by_id = {item.id: item for item in result.items}
    assert by_id["deepseek-v4.1-flash"].inputs == ["text", "image"]
    assert by_id["mistral-nemo"].inputs == ["text"]
    assert by_id["fake-vision-model"].inputs == ["text"]


async def test_discovery_uses_duration_cost_when_minute_price_is_missing(app, owner) -> None:
    catalog = {"transcriptions": {"audio-b": {"provider": "openai", "duration_cost": 0.75}}}
    models = {"data": [{"id": "audio-b"}]}

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog=catalog),
    )
    audio = result.items[0]
    assert audio.price_unit == "minute"
    assert (audio.price_from, audio.price_to) == (0.75, 0.75)


async def test_discovery_adds_chat_models_missing_from_the_endpoint(app, owner) -> None:
    catalog = {
        "chat": {
            "known-model": {"provider": "openai", "prompt_cost": 1, "completion_cost": 2},
            "extra-model": {"provider": "meta", "prompt_cost": 5, "completion_cost": 6},
        }
    }
    models = {"data": [{"id": "known-model"}]}

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog=catalog),
    )
    assert "extra-model" in result.models
    extra = next(item for item in result.items if item.id == "extra-model")
    assert extra.category == "chat" and extra.selectable is True
    assert extra.provider == "meta"
    assert (extra.input_price, extra.output_price) == (5, 6)


async def test_discovery_labels_unknown_models_as_preset_or_other(app, owner) -> None:
    models = {
        "data": [
            {"id": "alias", "owned_by": "preset"},
            {"id": "mystery", "owned_by": "acme"},
        ]
    }

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog={"chat": {}}),
    )
    by_id = {item.id: item for item in result.items}

    # AITunnel's own preset entries stay selectable and carry no catalog price.
    assert by_id["alias"].category == "preset"
    assert by_id["alias"].selectable is True
    assert by_id["alias"].input_price is None

    # Anything else is not a chat model we can use.
    assert by_id["mystery"].category == "other"
    assert by_id["mystery"].selectable is False


async def test_discovery_falls_back_to_chat_when_public_catalog_fails(app, owner) -> None:
    models = {"data": [{"id": "gpt-4o", "owned_by": "preset"}]}

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog={}, catalog_status=500),
    )
    item = result.items[0]
    assert item.category == "chat" and item.selectable is True
    assert item.price_unit == "tokens"
    assert (item.input_price, item.output_price) == (None, None)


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
    assert result.items[0].category == "chat"
    assert result.items[0].selectable is True
    assert result.items[0].price_unit == "tokens"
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


async def test_discovery_parses_context_length(app, owner) -> None:
    transport = json_transport(
        {
            "object": "list",
            "data": [
                {"id": "model-a", "context_length": 1_000_000},
                {"id": "model-b", "context_length": 131072, "owned_by": "openai"},
                {"id": "model-c", "context_window": 200000},
                {"id": "model-bad", "context_length": "1M"},
            ],
        }
    )

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.example.test/v1", api_key=API_KEY),
        transport,
    )
    by_id = {item.id: item for item in result.items}
    assert by_id["model-a"].context_length == 1_000_000
    assert by_id["model-b"].context_length == 131072
    assert by_id["model-c"].context_length == 200000
    assert by_id["model-bad"].context_length is None


async def test_discovery_disambiguates_missing_context_length(app, owner) -> None:
    transport = json_transport(
        {"data": [{"id": "plain-model"}]},
    )
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.example.test/v1", api_key=API_KEY),
        transport,
    )
    assert result.items[0].context_length is None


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


async def test_discovery_default_capabilities_are_text_to_text(app, owner) -> None:
    """Without vision_models every discovered model is text/text, except images."""
    app.state.settings.vision_models = []
    catalog = {
        "chat": {"chat-a": {"provider": "openai", "prompt_cost": 1, "completion_cost": 2}},
        "images": {
            "image-a": {
                "provider": "openai",
                "min_price_per_image": 1,
                "max_price_per_image": 2,
            }
        },
    }
    models = {"data": [{"id": "chat-a"}, {"id": "image-a"}]}

    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.aitunnel.ru/v1", api_key=API_KEY),
        aitunnel_transport(models=models, catalog=catalog),
    )
    by_id = {item.id: item for item in result.items}

    assert by_id["chat-a"].inputs == ["text"]
    assert by_id["chat-a"].outputs == ["text"]

    assert by_id["image-a"].inputs == ["text"]
    assert by_id["image-a"].outputs == ["image"]


async def test_discovery_marks_configured_vision_models(app, owner) -> None:
    """A chat model in vision_models becomes text+image after discovery."""
    app.state.settings.vision_models = ["MY-CHAT-MODEL"]  # case-insensitive match
    transport = json_transport(
        {"data": [{"id": "my-chat-model"}, {"id": "plain-model"}]},
    )
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.example.test/v1", api_key=API_KEY),
        transport,
    )
    by_id = {item.id: item for item in result.items}

    assert by_id["my-chat-model"].category == "chat"
    assert by_id["my-chat-model"].inputs == ["text", "image"]
    assert by_id["my-chat-model"].outputs == ["text"]

    # Not configured -> stays text/text.
    assert by_id["plain-model"].inputs == ["text"]
    assert by_id["plain-model"].outputs == ["text"]


async def test_discovery_vision_heuristic_marks_known_ids_but_not_gemini(app, owner) -> None:
    """Conservative id-substring heuristic marks likely multimodal ids."""
    app.state.settings.vision_models = []
    transport = json_transport(
        {
            "data": [
                {"id": "qwen2-vl-72b"},
                {"id": "openai/gpt-4o-vision"},
                {"id": "gemini-3.8-flash"},
                {"id": "text-model"},
            ]
        },
    )
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://api.example.test/v1", api_key=API_KEY),
        transport,
    )
    by_id = {item.id: item for item in result.items}

    assert by_id["qwen2-vl-72b"].inputs == ["text", "image"]
    assert by_id["openai/gpt-4o-vision"].inputs == ["text", "image"]
    # gemini is intentionally NOT treated as vision-only.
    assert by_id["gemini-3.8-flash"].inputs == ["text"]
    assert by_id["text-model"].inputs == ["text"]


async def test_discovery_persists_capabilities_in_profile_snapshot(app, client, owner) -> None:
    """BUG-008 snapshot column carries inputs/outputs after discovery."""
    enable_secrets(app)
    app.state.settings.vision_models = ["vision-model-a"]
    created = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "AITunnel",
            "kind": "openai_compatible",
            "base_url": "https://api.aitunnel.test/v1",
            "api_key": API_KEY,
            "models": ["vision-model-a"],
            "default_model": "vision-model-a",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    profile_id = uuid.UUID(created.json()["id"])

    transport = json_transport(
        {"data": [{"id": "vision-model-a"}, {"id": "image-only"}]},
    )
    await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(profile_id=profile_id),
        transport,
    )

    async with app.state.db.session_factory() as session:
        from app.models.provider_profile import ProviderProfile

        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        snapshot = {item["id"]: item for item in profile.discovered_models or []}
        assert snapshot["vision-model-a"]["inputs"] == ["text", "image"]
        assert snapshot["vision-model-a"]["outputs"] == ["text"]
        assert snapshot["image-only"]["inputs"] == ["text"]
        assert snapshot["image-only"]["outputs"] == ["text"]


def test_openrouter_prices_convert_usd_to_rub_per_million(app: Any) -> None:
    from app.schemas.provider_profiles import DiscoveredModel
    from app.services.provider_models import _apply_openrouter_prices

    data = {
        "data": [
            {
                "id": "openai/gpt-5.6",
                "pricing": {"prompt": "0.00000250", "completion": "0.00001000"},
            },
            {
                "id": "deepseek/deepseek-v4",
                "pricing": {"prompt": "0.00000025", "completion": "0.00000025"},
            },
        ]
    }
    items = [
        DiscoveredModel(
            id="openai/gpt-5.6",
            category="chat",
            selectable=True,
            price_unit="tokens",
            input_price=None,
            output_price=None,
        ),
        DiscoveredModel(
            id="deepseek/deepseek-v4",
            category="chat",
            selectable=True,
            price_unit="tokens",
            input_price=5.0,
            output_price=None,
        ),
    ]
    _apply_openrouter_prices(data, items, rub_per_usd=90.0)
    gpt, deepseek = items
    assert gpt.input_price == pytest.approx(225.0)  # 2.5e-6 * 1e6 * 90
    assert gpt.output_price == pytest.approx(900.0)
    # Already-priced items are never overridden.
    assert deepseek.input_price == 5.0


def test_openrouter_image_prices_convert_usd_to_rub_per_image(app: Any) -> None:
    from app.schemas.provider_profiles import DiscoveredModel
    from app.services.provider_models import _apply_openrouter_image_prices

    data = {
        "data": [
            {
                "id": "google/gemini-2.5-flash-image",
                "pricing": {"image": "0.0400", "prompt": "0.00000005"},
            },
            {
                "id": "google/gemini-3-pro-image",
                # No per-image price published -> stays unpriced.
                "pricing": {"prompt": "0.00000005"},
            },
        ]
    }
    items = [
        DiscoveredModel(
            id="google/gemini-2.5-flash-image",
            category="images",
            selectable=True,
            price_unit=None,
            price_from=None,
            price_to=None,
        ),
        DiscoveredModel(
            id="google/gemini-3-pro-image",
            category="images",
            selectable=True,
            price_unit=None,
            price_from=None,
            price_to=None,
        ),
    ]
    _apply_openrouter_image_prices(data, items, rub_per_usd=90.0)
    priced, unpriced = items
    assert priced.price_unit == "image"
    assert priced.price_from == pytest.approx(3.6)  # 0.04 * 90, per image
    assert priced.price_to == priced.price_from
    # Token-priced/absent image cost must not fabricate a price.
    assert unpriced.price_from is None
    assert unpriced.price_unit is None


async def test_openrouter_discovery_applies_rub_prices(app: Any, owner: dict) -> None:
    transport = json_transport(
        {
            "data": [
                {
                    "id": "openai/gpt-5.6",
                    "pricing": {"prompt": "0.00000250", "completion": "0.00001000"},
                }
            ]
        }
    )
    app.state.settings.openrouter_rub_per_usd = 90.0
    result = await run_discovery(
        app,
        owner["user"]["id"],
        ModelDiscoveryRequest(base_url="https://openrouter.ai/api/v1", api_key=API_KEY),
        transport,
    )
    item = next(i for i in result.items if i.id == "openai/gpt-5.6")
    assert result.price_currency == "USD"
    assert item.price_unit == "tokens"
    assert item.input_price == pytest.approx(225.0)
    assert item.output_price == pytest.approx(900.0)


def test_openrouter_image_models_rerouted_to_images(app: Any) -> None:
    from app.schemas.provider_profiles import DiscoveredModel
    from app.services.provider_models import _reclassify_openrouter_modalities

    data = {
        "data": [
            {"id": "openai/gpt-image-1", "modalities": {"input": ["text"], "output": ["image"]}},
            {"id": "meta/llama", "modalities": {"input": ["text"], "output": ["text"]}},
        ]
    }
    items = [
        DiscoveredModel(id="openai/gpt-image-1", category="chat", selectable=True),
        DiscoveredModel(id="meta/llama", category="chat", selectable=True),
    ]
    _reclassify_openrouter_modalities(data, items)
    by_id = {i.id: i for i in items}
    assert by_id["openai/gpt-image-1"].category == "images"
    assert by_id["openai/gpt-image-1"].outputs == ["image"]
    assert by_id["openai/gpt-image-1"].price_unit is None
    assert by_id["meta/llama"].category == "chat"
