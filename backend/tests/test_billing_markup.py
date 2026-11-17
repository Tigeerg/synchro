from __future__ import annotations

import uuid

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.models.chat import Conversation
from app.models.platform_provider import PlatformProvider
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.services.provider_resolution import resolve_conversation_provider

SECRETS_KEY = "billing-markup-secrets-key-32-characters"
API_KEY = "plat-sk-markup-key-1234"
AITUNNEL_BASE = "https://api.aitunnel.ru/v1"
MARKUP = 2.0


def enable_secrets(app, key: str = SECRETS_KEY) -> None:
    app.state.settings.secrets_key = SecretStr(key)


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


async def create_platform_provider(app, *, base_url: str = AITUNNEL_BASE) -> PlatformProvider:
    from app.core.secrets import encrypt_secret

    provider = PlatformProvider(
        name="AITunnel",
        kind="openai_compatible",
        base_url=base_url,
        api_key_encrypted=encrypt_secret(API_KEY, SECRETS_KEY),
        api_key_hint=API_KEY[-4:],
        models=["model-a", "model-b"],
        default_model="model-a",
        prices={"model-a": [1.0, 2.0]},
        enabled=True,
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


async def _resolve_for_user(app, user_id: str):
    async with app.state.db.session_factory() as session:
        owner = await session.get(User, uuid.UUID(user_id))
        assert owner is not None
        conversation = Conversation(user_id=owner.id, model="model-a", title="New chat")
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return (
            await resolve_conversation_provider(session, app.state.settings, conversation),
            conversation.id,
        )


# --- config ----------------------------------------------------------------


def test_price_markup_default_is_1_0_no_markup() -> None:
    # Default is 1.0 = NO markup: we bill the provider's exact cost. A margin
    # can be raised later via SYNCHRO_PRICE_MARKUP.
    assert Settings().price_markup == pytest.approx(1.0)
    # Raised via env: still works.
    assert Settings(price_markup=1.2).price_markup == pytest.approx(1.2)


def test_price_markup_clamps_below_one_to_one() -> None:
    assert Settings(price_markup=0.5).price_markup == pytest.approx(1.0)
    assert Settings(price_markup=-3).price_markup == pytest.approx(1.0)
    # A value >= 1 is kept as-is.
    assert Settings(price_markup=1.5).price_markup == pytest.approx(1.5)


# --- chat cost -------------------------------------------------------------


async def test_platform_chat_prices_are_catalog_actual_times_markup(
    client: httpx.AsyncClient, app, monkeypatch
) -> None:
    """Platform-key chat prices = AITunnel catalog actual x markup."""
    enable_secrets(app)
    provider = await create_platform_provider(app)
    user = await register_user(client, "chat-markup@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    async def fake_catalog(**kwargs) -> dict:
        return {
            "chat": {
                "model-a": {"prompt_cost": 10, "completion_cost": 20},
                "model-b": {"prompt_cost": 30, "completion_cost": 40},
            }
        }

    monkeypatch.setattr(
        "app.services.provider_resolution.fetch_aitunnel_catalog_index", fake_catalog
    )
    app.state.settings.price_markup = MARKUP

    resolved, _ = await _resolve_for_user(app, user["user"]["id"])

    assert resolved.config is not None
    assert resolved.config.prices == {
        "model-a": [20.0, 40.0],  # (10, 20) x 2
        "model-b": [60.0, 80.0],  # (30, 40) x 2
    }


async def test_platform_chat_prices_fallback_to_stored_prices_times_markup(
    client: httpx.AsyncClient, app, monkeypatch
) -> None:
    """Without a catalog, the provider's stored prices are used, still x markup."""
    enable_secrets(app)
    # A non-AITunnel host -> catalog is never consulted.
    provider = await create_platform_provider(app, base_url="https://api.other.test/v1")
    user = await register_user(client, "chat-stored@example.com")
    await set_user_platform(app, user["user"]["id"], tier="managed", provider_id=provider.id)

    called = {"n": 0}

    async def fake_catalog(**kwargs) -> dict:
        called["n"] += 1
        return {}

    monkeypatch.setattr(
        "app.services.provider_resolution.fetch_aitunnel_catalog_index", fake_catalog
    )
    app.state.settings.price_markup = MARKUP

    resolved, _ = await _resolve_for_user(app, user["user"]["id"])

    assert resolved.config is not None
    assert called["n"] == 0  # non-AITunnel host never fetches the catalog
    assert resolved.config.prices == {
        "model-a": [2.0, 4.0],  # stored (1.0, 2.0) x 2
    }


async def test_byok_chat_prices_are_unmarked_up(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """A user's OWN profile (BYOK) keeps its own prices with no markup."""
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        profile = ProviderProfile(
            user_id=user.id,
            name="Own",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            models=["own-a"],
            default_model="own-a",
            prices={"own-a": [7.0, 9.0]},
            enabled=True,
        )
        session.add(profile)
        await session.flush()
        conversation = Conversation(
            user_id=user.id,
            provider_profile_id=profile.id,
            model="own-a",
            title="New chat",
        )
        session.add(conversation)
        await session.commit()

        app.state.settings.price_markup = MARKUP
        resolved = await resolve_conversation_provider(session, app.state.settings, conversation)

    assert resolved.profile is not None
    assert resolved.config is not None
    # BYOK prices are informational -> unchanged, no markup applied.
    assert resolved.config.prices == {"own-a": [7.0, 9.0]}


# --- image cost ------------------------------------------------------------


async def test_platform_image_cost_is_catalog_average_times_markup(
    app, owner: dict, monkeypatch
) -> None:
    """A platform-key image is metered at (min+max)/2 x markup."""
    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    enable_secrets(app)
    provider = await create_platform_provider(app)
    user_id = uuid.UUID(owner["user"]["id"])
    # Grant the owner a managed tier with this platform provider so the
    # platform image path is exercised.
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.tier = "managed"
        user.platform_provider_id = provider.id
        conv = Conversation(user_id=user_id, title="Chat", model="model-a", image_model=None)
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        # Catalog range: (0.4, 0.6) -> average 0.5 -> x markup 2.0 = 1.0.
        async def fake_ranges(**kwargs) -> dict:
            return {"model-a": (0.4, 0.6)}

        monkeypatch.setattr(images_mod, "fetch_aitunnel_image_price_ranges", fake_ranges)
        app.state.settings.price_markup = MARKUP
        await images_mod._record_image_usage(
            session,
            app.state.settings,
            None,
            conv,
            "model-a",
            platform_provider=provider,
        )

    async with app.state.db.session_factory() as session:
        row = (
            (
                await session.execute(
                    select(ImageUsage).where(
                        ImageUsage.user_id == user_id, ImageUsage.model == "model-a"
                    )
                )
            )
            .scalars()
            .first()
        )
    assert row is not None
    assert row.provider == "openai_compatible"
    assert float(row.cost_rub) == pytest.approx(1.0)  # (0.4+0.6)/2 x 2


async def test_byok_image_cost_is_unmarked_up(app, owner: dict) -> None:
    """A user's OWN profile image is metered at its discovered price, no markup."""
    from sqlalchemy import select

    from app.models.image_usage import ImageUsage

    app.state.settings.price_markup = MARKUP
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="own-images",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-m",
            prices={},
            discovered_models=[
                {
                    "id": "img-m",
                    "category": "images",
                    "selectable": False,
                    "price_unit": "image",
                    "price_from": 0.25,
                    "price_to": 0.25,
                    "context_length": None,
                }
            ],
        )
        session.add(profile)
        await session.commit()
        conv = Conversation(
            user_id=user_id,
            title="Chat",
            model="test-model",
            image_model=None,
            provider_profile_id=profile.id,
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        import app.services.ai.images as images_mod

        await images_mod._record_image_usage(session, app.state.settings, profile, conv, "img-m")

    async with app.state.db.session_factory() as session:
        row = (
            (
                await session.execute(
                    select(ImageUsage).where(
                        ImageUsage.user_id == user_id, ImageUsage.model == "img-m"
                    )
                )
            )
            .scalars()
            .first()
        )
    assert row is not None
    # BYOK is informational -> discovered price 0.25 unchanged (no markup).
    assert float(row.cost_rub) == pytest.approx(0.25)


# --- speech cost -----------------------------------------------------------


async def test_tts_yandex_cost_is_marked_up(tmp_path, monkeypatch) -> None:
    from app.services import tts as tts_service

    settings = Settings(
        environment="test",
        jwt_secret="test-secret-at-least-32-characters-long",
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        tts_voices_dir=str(tmp_path / "voices"),
        tts_piper_path="/opt/piper/piper",
        yandex_tts_api_key="secret-key-123",
        yandex_tts_folder_id="folder-abc",
        yandex_tts_price_per_million=1000.0,
        price_markup=MARKUP,
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"AUD")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    reports: list[tuple[str, str, int, float]] = []

    async def sink(provider: str, voice: str, chars: int, cost: float) -> None:
        reports.append((provider, voice, chars, cost))

    try:
        await tts_service.synthesize_with_type(
            settings,
            "abc",
            voice="yandex:ermil",
            http_client=client,
            on_synthesized=sink,
        )
    finally:
        await client.aclose()
        tts_service.clear_tts_cache()

    provider, voice, chars, cost = reports[0]
    assert provider == "yandex"
    assert chars == 3
    # (3 * 1000 / 1e6) x markup 2.0 = 0.006.
    assert cost == pytest.approx(3 * 1000 / 1_000_000 * MARKUP, rel=1e-6)


async def test_stt_cost_is_marked_up() -> None:
    from app.services.stt_usage import record_stt_usage

    settings = Settings(
        environment="test",
        jwt_secret="test-secret-at-least-32-characters-long",
        yandex_tts_api_key="stt-key",
        yandex_tts_folder_id="folder-1",
        yandex_stt_price_per_minute=30.0,
        price_markup=MARKUP,
    )

    class _FakeSession:
        def __init__(self) -> None:
            self.added = None

        def add(self, obj) -> None:
            self.added = obj

        async def commit(self) -> None:
            pass

        async def rollback(self) -> None:
            pass

    session = _FakeSession()
    await record_stt_usage(session, settings, uuid.uuid4(), 120)  # type: ignore[arg-type]
    # (120/60 * 30 RUB/min) x markup 2.0 = 120 RUB.
    assert float(session.added.cost_rub) == pytest.approx(120.0)
