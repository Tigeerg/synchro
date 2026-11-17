from __future__ import annotations

import uuid

import httpx
import pytest
from pydantic import SecretStr

from app.core.secrets import decrypt_secret, encrypt_secret
from app.models.chat import Conversation
from app.models.platform_provider import PlatformProvider
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.services.errors import QuotaExceededError
from app.services.provider_resolution import (
    NO_PROVIDER_CONFIGURED_MESSAGE,
    ProviderConfigurationError,
    resolve_conversation_provider,
    resolve_user_provider,
)
from app.services.quotas import check_quota

SECRETS_KEY = "platform-resolution-secrets-key-32-characters"
API_KEY = "plat-sk-platform-key-1234"
PLAT_BASE = "https://api.platform.test/v1"
PLAT_MODELS = ["plat-a", "plat-b"]


def enable_secrets(app, key: str = SECRETS_KEY) -> None:
    app.state.settings.secrets_key = SecretStr(key)


async def create_platform_provider(
    app,
    *,
    enabled: bool = True,
    kind: str = "openai_compatible",
    models: list[str] | None = None,
    default_model: str | None = None,
    api_key: str = API_KEY,
) -> PlatformProvider:
    models = models or list(PLAT_MODELS)
    default_model = default_model or models[0]
    provider = PlatformProvider(
        name="Platform",
        kind=kind,
        base_url=PLAT_BASE,
        api_key_encrypted=encrypt_secret(api_key, SECRETS_KEY),
        api_key_hint=api_key[-4:],
        models=models,
        default_model=default_model,
        prices={"plat-a": [1.0, 2.0]},
        enabled=enabled,
    )
    async with app.state.db.session_factory() as session:
        session.add(provider)
        await session.commit()
        await session.refresh(provider)
        return provider


async def set_user_platform(app, user_id, *, tier: str, provider_id) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(user_id))
        assert user is not None
        user.tier = tier
        user.platform_provider_id = provider_id
        await session.commit()


async def register_user(client: httpx.AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }


async def _resolve_for_user(app, user_id: str):
    async with app.state.db.session_factory() as session:
        owner = await session.get(User, uuid.UUID(user_id))
        assert owner is not None
        conversation = Conversation(user_id=owner.id, model="plat-a", title="New chat")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return (
            await resolve_conversation_provider(session, app.state.settings, conversation),
            conversation.id,
        )


async def test_managed_user_with_platform_provider_uses_platform_key(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, default_model="plat-b")
    user = await register_user(client, "managed@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    resolved, _ = await _resolve_for_user(app, user["user"]["id"])

    assert resolved.profile is None
    assert resolved.config is not None
    assert resolved.config.base_url == PLAT_BASE
    assert resolved.config.api_key == API_KEY
    assert list(resolved.config.models) == PLAT_MODELS
    assert resolved.config.default_model == "plat-b"


async def test_trial_user_with_platform_provider_uses_platform_key(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, default_model="plat-a")
    user = await register_user(client, "trial@example.com")
    await set_user_platform(app, user["user"]["id"], tier="trial", provider_id=provider.id)

    resolved, _ = await _resolve_for_user(app, user["user"]["id"])

    assert resolved.config is not None
    assert resolved.config.base_url == PLAT_BASE
    assert resolved.config.api_key == API_KEY


async def test_disabled_platform_provider_raises_for_non_owner(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, enabled=False)
    user = await register_user(client, "disabled@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    # A disabled platform provider resolves to nothing; the non-owner has no own
    # profile, so the global `.env` provider must NOT serve them.
    with pytest.raises(ProviderConfigurationError):
        await _resolve_for_user(app, user["user"]["id"])


async def test_managed_user_without_platform_provider_raises_for_non_owner(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    user = await register_user(client, "noprovider@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=None)

    # No assigned platform provider and no own profile: a non-owner must not be
    # silently served by the global `.env` provider.
    with pytest.raises(ProviderConfigurationError):
        await _resolve_for_user(app, user["user"]["id"])


async def test_byok_user_without_platform_or_profile_raises_for_non_owner(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app)
    user = await register_user(client, "byok@example.com")
    await set_user_platform(app, user["user"]["id"], tier="byok", provider_id=provider.id)

    # `byok` never uses the platform provider; with no own profile the non-owner
    # must get a clear configuration error, not the global provider.
    with pytest.raises(ProviderConfigurationError):
        await _resolve_for_user(app, user["user"]["id"])


async def test_own_user_profile_still_wins_over_platform(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app)
    user = await register_user(client, "withprofile@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    async with app.state.db.session_factory() as session:
        owner_row = await session.get(User, uuid.UUID(user["user"]["id"]))
        assert owner_row is not None
        profile = ProviderProfile(
            user_id=owner_row.id,
            name="Own",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            models=["own-a"],
            default_model="own-a",
            enabled=True,
        )
        session.add(profile)
        await session.flush()
        conversation = Conversation(
            user_id=owner_row.id,
            provider_profile_id=profile.id,
            model="own-a",
            title="New chat",
        )
        session.add(conversation)
        await session.commit()

        resolved = await resolve_conversation_provider(session, app.state.settings, conversation)

    assert resolved.profile is not None
    assert str(resolved.profile.id) == str(profile.id)
    assert list(resolved.config.models) == ["own-a"]


async def test_create_conversation_uses_platform_default_for_managed(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, default_model="plat-b")
    user = await register_user(client, "create-managed@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    response = await client.post("/api/v1/conversations", json={}, headers=user["headers"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["model"] == "plat-b"
    assert body["provider_profile_id"] is None


async def test_create_conversation_rejects_model_outside_platform(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, default_model="plat-b")
    user = await register_user(client, "create-reject@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    response = await client.post(
        "/api/v1/conversations",
        json={"model": "some-other-model"},
        headers=user["headers"],
    )
    assert response.status_code == 409


async def test_update_conversation_uses_platform_models_for_managed(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app, default_model="plat-b")
    user = await register_user(client, "update-managed@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    created = await client.post("/api/v1/conversations", json={}, headers=user["headers"])
    assert created.status_code == 201, created.text
    cid = created.json()["id"]

    ok = await client.patch(
        f"/api/v1/conversations/{cid}", json={"model": "plat-a"}, headers=user["headers"]
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["model"] == "plat-a"

    rejected = await client.patch(
        f"/api/v1/conversations/{cid}", json={"model": "some-other-model"}, headers=user["headers"]
    )
    assert rejected.status_code == 409


async def test_quota_blocks_managed_user_over_limit(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app)
    user = await register_user(client, "quota@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    # The app fixture runs the business edition (enforce_quota True); a 0 limit
    # blocks any usage because current-month usage (0) is already >= 0.
    async with app.state.db.session_factory() as session:
        owner_row = await session.get(User, uuid.UUID(user["user"]["id"]))
        assert owner_row is not None
        owner_row.monthly_token_limit = 0
        await session.commit()
        try:
            await check_quota(session, owner_row.id, app.state.settings)
        except QuotaExceededError:
            pass
        else:
            raise AssertionError("quota must block a managed user over the limit")


async def test_platform_key_decrypts_and_never_leaks_plaintext(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    enable_secrets(app)
    provider = await create_platform_provider(app)
    # At rest the key is encrypted and the plaintext never appears.
    assert provider.api_key_encrypted != API_KEY
    assert API_KEY not in provider.api_key_encrypted
    assert decrypt_secret(provider.api_key_encrypted, SECRETS_KEY) == API_KEY

    user = await register_user(client, "enc@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    resolved, _ = await _resolve_for_user(app, user["user"]["id"])

    assert resolved.config is not None
    assert resolved.config.api_key == API_KEY
    # The plaintext never appears in the encrypted config surface.
    assert API_KEY not in provider.api_key_encrypted


async def test_non_owner_chat_stream_returns_422_without_provider(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    user = await register_user(client, "no-config@example.com")

    created = await client.post("/api/v1/conversations", json={}, headers=user["headers"])
    assert created.status_code == 201, created.text
    cid = created.json()["id"]

    response = await client.post(
        f"/api/v1/conversations/{cid}/messages/stream",
        json={"content": "hello"},
        headers=user["headers"],
    )
    assert response.status_code == 422
    assert NO_PROVIDER_CONFIGURED_MESSAGE in response.json()["detail"]


async def test_non_owner_with_own_profile_uses_own(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    user = await register_user(client, "own-profile@example.com")
    profile = await client.post(
        "/api/v1/provider-profiles",
        json={
            "name": "Own",
            "kind": "openai_compatible",
            "base_url": "https://profile.example/v1",
            "api_key": "sk-test-key-0000",
            "models": ["own-a"],
            "default_model": "own-a",
        },
        headers=user["headers"],
    )
    assert profile.status_code == 201, profile.text
    profile_id = profile.json()["id"]

    created = await client.post(
        "/api/v1/conversations",
        json={"provider_profile_id": profile_id, "model": "own-a"},
        headers=user["headers"],
    )
    assert created.status_code == 201, created.text

    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, uuid.UUID(created.json()["id"]))
        resolved = await resolve_conversation_provider(session, app.state.settings, conv)

    assert resolved.profile is not None
    assert str(resolved.profile.id) == profile_id
    assert resolved.config is not None
    assert list(resolved.config.models) == ["own-a"]


async def test_resolve_user_provider_non_owner_without_config_returns_none(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    user = await register_user(client, "bg-none@example.com")

    async with app.state.db.session_factory() as session:
        resolved = await resolve_user_provider(
            session, app.state.settings, uuid.UUID(user["user"]["id"])
        )

    # A non-owner with no own profile and no platform provider must be skipped,
    # not silently served by the global `.env` provider.
    assert resolved is None


async def test_resolve_user_provider_owner_uses_global_non_mock(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch
) -> None:
    # The global `.env` provider is the last fallback for the owner with any
    # real provider; `mock` is internal-only and never used for background work
    # (so no fake file summaries are stored).
    monkeypatch.setattr(app.state.settings, "ai_provider", "openai_compatible")

    async with app.state.db.session_factory() as session:
        resolved = await resolve_user_provider(
            session, app.state.settings, uuid.UUID(owner["user"]["id"])
        )

    assert resolved is not None
    assert resolved.profile is None
    assert resolved.config is None

    # Under mock (tests/dev) background work is skipped entirely.
    monkeypatch.setattr(app.state.settings, "ai_provider", "mock")
    async with app.state.db.session_factory() as session:
        skipped = await resolve_user_provider(
            session, app.state.settings, uuid.UUID(owner["user"]["id"])
        )
    assert skipped is None
