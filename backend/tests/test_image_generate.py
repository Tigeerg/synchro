from __future__ import annotations

import base64
import json
import uuid

import httpx
import pytest

from app.models.chat import Conversation
from app.models.platform_provider import PlatformProvider
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.services.ai.images import (
    GeneratedImage,
    ImageClient,
    ImageGenerationError,
    build_generation_payload,
    generate_image_for_conversation,
)
from app.services.chat import _resolve_skills, _tool_specs
from app.skills.handlers import (
    HANDLERS,
    SkillContext,
    SkillError,
    generate_image,
    get_handler,
)
from app.skills.registry import load_skills

from .conftest import register_second_user

_PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"
_PNG_URL = "https://cdn.example.com/pics/out.png"


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# --- image client: request shape / auth / b64 / url / errors ------------------


async def test_image_client_sends_correct_request_and_auth() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_PNG)}]})

    client = ImageClient(
        api_key="secret-key",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(handler),
    )
    result = await client.generate("gpt-image-1", "a red cat", "1024x1024")

    assert result.data == _PNG
    request = captured["request"]
    assert str(request.url) == "https://api.example.com/v1/images/generations"
    assert request.headers["Authorization"] == "Bearer secret-key"
    assert request.headers["Content-Type"].startswith("application/json")
    body = json.loads(request.content)
    assert body == {
        "model": "gpt-image-1",
        "prompt": "a red cat",
        "n": 1,
        "response_format": "b64_json",
        "size": "1024x1024",
    }


async def test_image_client_b64_json_without_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_PNG)}]})

    client = ImageClient(
        api_key="",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(handler),
    )
    result = await client.generate("gpt-image-1", "a cat")
    assert result.data == _PNG
    assert result.ext == "png"
    assert result.mime == "image/png"


async def test_image_client_handles_url_result_offline() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://cdn.example.com"):
            return httpx.Response(200, content=_PNG)
        return httpx.Response(200, json={"data": [{"url": _PNG_URL}]})

    client = ImageClient(
        api_key="k",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(handler),
    )
    result = await client.generate("dall-e-3", "a cat")
    assert result.data == _PNG
    assert result.ext == "png"
    assert result.mime == "image/png"


async def test_image_client_network_error_is_clean() -> None:
    async def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    client = ImageClient(
        api_key="k",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(boom),
    )
    with pytest.raises(ImageGenerationError, match="недоступен"):
        await client.generate("gpt-image-1", "cat")


async def test_image_client_http_error_is_clean() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text='{"error":"bad key"}')

    client = ImageClient(
        api_key="k",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(handler),
    )
    with pytest.raises(ImageGenerationError, match="ошибку"):
        await client.generate("gpt-image-1", "cat")


async def test_image_client_empty_result_is_clean() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    client = ImageClient(
        api_key="k",
        base_url="https://api.example.com/v1",
        timeout_seconds=30,
        transport=_transport(handler),
    )
    with pytest.raises(ImageGenerationError, match="не вернул изображение"):
        await client.generate("gpt-image-1", "cat")


def test_build_generation_payload_omits_size_when_none() -> None:
    assert build_generation_payload("m", "p", None) == {
        "model": "m",
        "prompt": "p",
        "n": 1,
        "response_format": "b64_json",
    }


def test_build_generation_payload_drops_unsupported_size() -> None:
    # 256x256 / 512x512 are rejected by gpt-image models (HTTP 400); they must be
    # dropped so the provider default size is used instead.
    assert "size" not in build_generation_payload("m", "p", "256x256")
    assert "size" not in build_generation_payload("m", "p", "512x512")
    assert build_generation_payload("m", "p", "1024x1024")["size"] == "1024x1024"


async def test_image_client_retries_without_size_on_400() -> None:
    from app.services.ai.images import ImageClient

    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if "size" in body:
            return httpx.Response(400, text="invalid size")
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_PNG)}]})

    client = ImageClient(
        api_key="k",
        base_url="https://api.example.com/v1",
        timeout_seconds=5,
        transport=_transport(handler),
    )
    result = await client.generate("m", "a cat", "1024x1024")
    assert result.data == _PNG
    assert len(calls) == 2
    assert "size" not in calls[1]


def test_image_model_price_uses_first_element() -> None:
    from app.api.routes.image_models import image_model_price

    class FakeSettings:
        ai_prices = {"dall-e-3": (0.04, 0.0), "free": (0.0, 0.0)}

    assert image_model_price(FakeSettings(), "dall-e-3") == 0.04  # type: ignore[arg-type]
    assert image_model_price(FakeSettings(), "free") is None
    assert image_model_price(FakeSettings(), "missing") is None


# --- default model resolution --------------------------------------------------


async def test_generate_image_for_conversation_uses_chat_image_model(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.ai_base_url = "https://api.test/v1"

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = Conversation(
            user_id=user.id,
            title="Chat",
            model="test-model",
            image_model="gpt-image-1",
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        result = await generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )
    assert called["model"] == "gpt-image-1"
    assert result.data == _PNG


async def test_generate_image_records_conversation_id(app, owner: dict, monkeypatch) -> None:
    from sqlalchemy import select

    from app.models.image_usage import ImageUsage

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = "dall-e-3"
    app.state.settings.ai_base_url = "https://api.test/v1"

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        conv_id = conv.id
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")

    async with app.state.db.session_factory() as session:
        rows = (await session.execute(select(ImageUsage))).scalars().all()
    assert len(rows) == 1
    assert rows[0].conversation_id == conv_id
    assert rows[0].user_id == uuid.UUID(owner["user"]["id"])


async def test_generate_image_for_conversation_falls_back_to_default(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = "dall-e-3"
    app.state.settings.ai_base_url = "https://api.test/v1"

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
    assert called["model"] == "dall-e-3"


async def test_generate_image_non_owner_without_provider_raises(app, client, owner: dict) -> None:
    from tests.conftest import register_second_user

    other = await register_second_user(client)
    app.state.settings.default_image_model = "dall-e-3"
    app.state.settings.ai_base_url = "https://api.test/v1"

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(other["user"]["id"]))
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        # A non-owner with no own profile and no platform provider must not fall
        # back to the global `.env` image provider.
        with pytest.raises(ImageGenerationError, match="API не настроен"):
            await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")


async def test_generate_image_owner_without_provider_uses_global(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = "dall-e-3"
    app.state.settings.ai_base_url = "https://api.test/v1"

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conv = Conversation(user_id=user.id, title="Chat", model="test-model")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        # The owner may still image-generate on the global `.env` provider.
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
    assert called["model"] == "dall-e-3"


async def test_generate_image_for_conversation_requires_model(app) -> None:
    app.state.settings.default_image_model = None

    class _Conv:
        image_model = None

    with pytest.raises(ImageGenerationError, match="модель изображений не выбрана"):
        await generate_image_for_conversation(
            None,
            app.state.settings,
            _Conv(),
            prompt="cat",  # type: ignore[arg-type]
        )


async def test_generate_image_for_conversation_uses_profile_default_image_model(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="profile-default-img",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-x",
            model_providers={},
            prices={},
            discovered_models=[],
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
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
    assert called["model"] == "img-x"


async def test_generate_image_for_conversation_falls_back_to_user_default(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        # Profile present but without an image default; account default applies.
        profile = ProviderProfile(
            user_id=user_id,
            name="no-img-default",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model=None,
            model_providers={},
            prices={},
            discovered_models=[],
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
        user.default_image_model = "img-user"
        await session.commit()
        await session.refresh(conv)
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
        user.default_image_model = None
        await session.commit()
    assert called["model"] == "img-user"


async def test_generate_image_for_conversation_profile_beats_user_default(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        profile = ProviderProfile(
            user_id=user_id,
            name="profile-beats-user",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-profile",
            model_providers={},
            prices={},
            discovered_models=[],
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
        user.default_image_model = "img-user"
        await session.commit()
        await session.refresh(conv)
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
        user.default_image_model = None
        await session.commit()
    assert called["model"] == "img-profile"


async def test_generate_image_for_conversation_chat_model_beats_profile_default(
    app, owner: dict, monkeypatch
) -> None:
    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="profile-vs-chat",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-profile",
            model_providers={},
            prices={},
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()
        conv = Conversation(
            user_id=user_id,
            title="Chat",
            model="test-model",
            image_model="img-chat",
            provider_profile_id=profile.id,
        )
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")
    assert called["model"] == "img-chat"


# --- image metering (Part 2) -------------------------------------------------


async def test_generate_image_records_usage_with_discovered_price(
    app, owner: dict, monkeypatch
) -> None:
    from sqlalchemy import select

    from app.models.image_usage import ImageUsage

    called: dict = {}

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        called["model"] = model
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="metered-images",
            kind="openai_compatible",
            base_url="https://profile.example/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-metered",
            model_providers={},
            prices={},
            discovered_models=[
                {
                    "id": "img-metered",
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
        await session.commit()  # noqa: S608
        conv = Conversation(
            user_id=user_id,
            title="Chat",
            model="test-model",
            image_model=None,
            provider_profile_id=profile.id,
        )
        session.add(conv)
        await session.commit()  # noqa: S608
        await session.refresh(conv)
        result = await generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )
    assert called["model"] == "img-metered"
    assert result.data == _PNG

    async with app.state.db.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(ImageUsage).where(
                        ImageUsage.user_id == user_id,
                        ImageUsage.model == "img-metered",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1
    row = rows[0]
    assert row.user_id == user_id
    assert row.provider == "openai_compatible"
    assert row.images == 1
    assert float(row.cost_rub) == pytest.approx(0.25)


async def test_generate_image_metering_failure_never_breaks_generation(
    app, owner: dict, monkeypatch
) -> None:
    """A failed ledger write (price source raising) must not break generation."""
    import app.services.ai.images as images_mod

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    async def boom_fetch(**kwargs):
        raise RuntimeError("catalog unavailable")

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    # AITunnel profile -> the metering falls through to the public-catalog fetch,
    # which raises here; the failure must be swallowed by the best-effort meter.
    monkeypatch.setattr(images_mod, "fetch_aitunnel_image_prices", boom_fetch)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="meter-fails",
            kind="openai_compatible",
            base_url="https://api.aitunnel.ru/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-x",
            model_providers={},
            prices={},
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()  # noqa: S608
        conv = Conversation(
            user_id=user_id,
            title="Chat",
            model="test-model",
            image_model=None,
            provider_profile_id=profile.id,
        )
        session.add(conv)
        await session.commit()  # noqa: S608
        await session.refresh(conv)
        result = await generate_image_for_conversation(
            session, app.state.settings, conv, prompt="cat"
        )
    assert result.data == _PNG


async def test_generate_image_metering_uses_aitunnel_catalog_price(
    app, owner: dict, monkeypatch
) -> None:
    """Cost source falls back to the AITunnel public catalog for AITunnel hosts."""
    from sqlalchemy import select

    import app.services.ai.images as images_mod
    from app.models.image_usage import ImageUsage

    async def fake_generate(self, model, prompt, size=None, **kwargs):
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=model)

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"img-cat": 0.42}

    monkeypatch.setattr(ImageClient, "generate", fake_generate)
    monkeypatch.setattr(images_mod, "fetch_aitunnel_image_prices", fake_fetch)
    app.state.settings.default_image_model = None
    user_id = uuid.UUID(owner["user"]["id"])

    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="aitunnel-meter",
            kind="openai_compatible",
            base_url="https://api.aitunnel.ru/v1",
            default_model="chat-1",
            models=["chat-1"],
            default_image_model="img-cat",
            model_providers={},
            prices={},
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()  # noqa: S608
        conv = Conversation(
            user_id=user_id,
            title="Chat",
            model="test-model",
            image_model=None,
            provider_profile_id=profile.id,
        )
        session.add(conv)
        await session.commit()  # noqa: S608
        await session.refresh(conv)
        await generate_image_for_conversation(session, app.state.settings, conv, prompt="cat")

    async with app.state.db.session_factory() as session:
        row = (
            (
                await session.execute(
                    select(ImageUsage).where(
                        ImageUsage.user_id == user_id, ImageUsage.model == "img-cat"
                    )
                )
            )
            .scalars()
            .first()
        )
    assert row is not None
    assert row.provider == "openai_compatible"
    assert float(row.cost_rub) == pytest.approx(0.42)


def _scratch_dir(app, tmp_path) -> str:
    scratch = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(scratch)
    return str(scratch)


async def _conversation(app, owner: dict, *, image_model: str | None) -> SkillContext:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        conversation = Conversation(
            user_id=user.id, title="Chat", model="test-model", image_model=image_model
        )
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )


# --- skill ---------------------------------------------------------------------


async def test_generate_image_is_registered_and_always_available(app, owner: dict) -> None:
    assert "generate_image" in HANDLERS
    assert get_handler("generate_image") is generate_image
    skill_row = next(skill for skill in load_skills() if skill.key == "generate_image")
    assert skill_row.danger == "confirm"
    assert any(skill.key == "generate_image" for skill in load_skills())
    context = await _conversation(app, owner, image_model=None)
    skills = _resolve_skills(context.conversation)
    assert any(skill.key == "generate_image" for skill in skills)
    assert any(spec.name == "generate_image" for spec in _tool_specs(skills))


async def test_generate_image_rejects_missing_prompt_and_bad_size(app, owner: dict) -> None:
    context = await _conversation(app, owner, image_model="gpt-image-1")
    with pytest.raises(SkillError, match="prompt"):
        await generate_image(context, {})
    with pytest.raises(SkillError, match="size"):
        await generate_image(context, {"prompt": "cat", "size": "999x999"})


async def test_generate_image_creates_downloadable_png(
    app, owner: dict, client, tmp_path, monkeypatch
) -> None:
    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner, image_model="gpt-image-1")

    async def fake_generate(session, settings, conversation, *, prompt, size=None, model=None):
        resolved = model or conversation.image_model or settings.default_image_model
        assert resolved == "gpt-image-1"
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model=resolved)

    import app.services.ai.images as images_mod

    monkeypatch.setattr(images_mod, "generate_image_for_conversation", fake_generate)

    result = await generate_image(context, {"prompt": "a cat"})
    payload = result.payload
    assert payload is not None
    assert payload["filename"].endswith(".png")
    assert payload["model"] == "gpt-image-1"
    conv_id = str(context.conversation.id)

    response = await client.get(
        f"/api/v1/conversations/{conv_id}/attachments/{payload['attachment_id']}/download",
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.content == _PNG


async def test_generate_image_attachment_is_conversation_scoped(
    app, owner: dict, client, tmp_path, monkeypatch
) -> None:
    from tests.conftest import register_second_user

    _scratch_dir(app, tmp_path)
    context = await _conversation(app, owner, image_model="gpt-image-1")

    async def fake_generate(session, settings, conversation, *, prompt, size=None, model=None):
        return GeneratedImage(data=_PNG, mime="image/png", ext="png", model="gpt-image-1")

    import app.services.ai.images as images_mod

    monkeypatch.setattr(images_mod, "generate_image_for_conversation", fake_generate)

    result = await generate_image(context, {"prompt": "a cat"})
    payload = result.payload
    assert payload is not None
    attachment_id = payload["attachment_id"]

    other = await register_second_user(client)
    async with app.state.db.session_factory() as session:
        other_user = await session.get(User, uuid.UUID(other["user"]["id"]))
        foreign = Conversation(user_id=other_user.id, title="Foreign", model="test-model")
        session.add(foreign)
        await session.commit()
        await session.refresh(foreign)
        foreign_id = str(foreign.id)

    response = await client.get(
        f"/api/v1/conversations/{foreign_id}/attachments/{attachment_id}/download",
        headers=other["headers"],
    )
    assert response.status_code == 404


# --- provider error surfaces as SkillError ------------------------------------
async def test_generate_image_provider_error_becomes_skill_error(
    app, owner: dict, monkeypatch
) -> None:
    context = await _conversation(app, owner, image_model="gpt-image-1")

    async def fake_generate(session, settings, conversation, *, prompt, size=None, model=None):
        raise ImageGenerationError("провайдер изображений недоступен")

    import app.services.ai.images as images_mod

    monkeypatch.setattr(images_mod, "generate_image_for_conversation", fake_generate)

    with pytest.raises(SkillError, match="недоступен"):
        await generate_image(context, {"prompt": "cat"})


# --- /image-models endpoint ----------------------------------------------------


async def _create_conversation_via_api(client, headers) -> dict:
    response = await client.post(
        "/api/v1/conversations",
        json={"model": "test-model", "title": "Chat"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_image_models_endpoint_sorted_by_price(app, client, owner) -> None:
    app.state.settings.image_models = ["dall-e-3", "gpt-image-1", "unknown-model"]
    app.state.settings.ai_prices = {
        "gpt-image-1": (0.10, 0.0),
        "dall-e-3": (0.04, 0.0),
    }
    response = await client.get("/api/v1/image-models", headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["dall-e-3", "gpt-image-1", "unknown-model"]
    assert items[0]["price_rub"] == 0.04
    assert items[1]["price_rub"] == 0.10
    assert items[2]["price_rub"] is None
    assert items[0]["name"]  # prettified, non-empty


async def test_image_models_endpoint_with_no_prices(app, client, owner) -> None:
    app.state.settings.image_models = ["a-model", "b-model"]
    app.state.settings.ai_prices = {}
    response = await client.get("/api/v1/image-models", headers=owner["headers"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["a-model", "b-model"]
    assert all(item["price_rub"] is None for item in items)


async def test_image_models_requires_auth(app, client) -> None:
    response = await client.get("/api/v1/image-models")
    assert response.status_code == 401


async def test_image_models_profile_catalog_with_price(app, client, owner) -> None:
    # A profile whose discovered snapshot has an images-category model with a
    # real per-image price (no settings.ai_prices entry required).
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="images-provider",
            kind="openai_compatible",
            default_model="img-prof-1",
            models=["img-prof-1"],
            image_models=["img-prof-1"],
            model_providers={},
            prices={},
            discovered_models=[
                {
                    "id": "img-prof-1",
                    "category": "images",
                    "selectable": False,
                    "price_unit": "image",
                    "price_from": 0.05,
                    "price_to": 0.05,
                    "context_length": None,
                }
            ],
        )
        session.add(profile)
        await session.commit()
        profile_id = str(profile.id)

    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["img-prof-1"]
    assert items[0]["price_rub"] == 0.05
    assert items[0]["name"]


async def test_image_models_excludes_unselected_discovered(app, client, owner) -> None:
    # A provider's whole discovered image catalog must NOT leak into the picker:
    # only the owner's selected image_models (or global defaults) are offered.
    # Regression for "can pick OpenRouter image models I never configured".
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="openrouter-like",
        base_url="https://openrouter.ai/api/v1",
        discovered_models=[
            {"id": "recraft/v4", "category": "images", "price_from": 0.1, "price_to": 0.1},
            {"id": "muse/image", "category": "images", "price_from": 0.2, "price_to": 0.2},
        ],
        # nothing selected
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    ids = [item["id"] for item in response.json()["items"]]
    assert "recraft/v4" not in ids
    assert "muse/image" not in ids
    assert ids == ["gpt-image-1"]


async def test_image_models_profile_falls_back_to_global(app, client, owner) -> None:
    # A profile with no discovered image models falls back to the global catalog.
    app.state.settings.image_models = ["global-img"]
    app.state.settings.ai_prices = {"global-img": (0.07, 0.0)}
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="no-images",
            kind="openai_compatible",
            default_model="chat-1",
            models=["chat-1", "chat-2"],
            model_providers={},
            prices={},
            discovered_models=[{"id": "chat-1", "category": "chat", "selectable": True}],
        )
        session.add(profile)
        await session.commit()
        profile_id = str(profile.id)

    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["global-img"]
    assert items[0]["price_rub"] == 0.07


async def test_image_models_profile_selection_returns_exactly_selected(
    app, client, owner, monkeypatch
) -> None:
    # Step 2.6.12: when a profile has image_models set, /image-models returns
    # exactly those ids (with prices when available), ignoring discovered and
    # global catalogs and the AITunnel enumeration.
    app.state.settings.image_models = ["global-img", "dall-e-3"]
    app.state.settings.ai_prices = {"discovered-img": (0.05, 0.0), "sel-b": (0.09, 0.0)}
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="selected-images",
            kind="openai_compatible",
            base_url="https://api.aitunnel.ru/v1",
            default_model="chat-1",
            models=["chat-1"],
            model_providers={},
            prices={},
            image_models=["sel-a", "sel-b"],
            discovered_models=[
                {"id": "sel-a", "category": "images", "selectable": True},
                {"id": "discovered-img", "category": "images", "selectable": False},
            ],
        )
        session.add(profile)
        await session.commit()
        profile_id = str(profile.id)

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"sel-a": 1.0, "aitunnel-only": 0.99}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    # Exactly the selected ids; prices resolved (sel-b from settings.ai_prices,
    # sel-a from AITunnel catalog since no discovered price).
    assert [item["id"] for item in items] == ["sel-b", "sel-a"]
    by_id = {item["id"]: item for item in items}
    assert by_id["sel-a"]["price_rub"] == 1.0
    assert by_id["sel-b"]["price_rub"] == 0.09
    assert "global-img" not in by_id
    assert "dall-e-3" not in by_id
    assert "discovered-img" not in by_id
    assert "aitunnel-only" not in by_id


async def test_image_models_profile_empty_selection_falls_back(app, client, owner) -> None:
    # Step 2.6.12: an empty image_models list keeps the existing fallback
    # behavior (discovered images -> global config).
    app.state.settings.image_models = ["global-img"]
    app.state.settings.ai_prices = {"global-img": (0.07, 0.0)}
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="empty-selection",
            kind="openai_compatible",
            default_model="chat-1",
            models=["chat-1"],
            model_providers={},
            prices={},
            image_models=[],
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()
        profile_id = str(profile.id)

    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["global-img"]
    assert items[0]["price_rub"] == 0.07


async def test_image_models_profile_of_another_user_returns_404(app, client, owner) -> None:
    from tests.conftest import register_second_user

    second = await register_second_user(client)
    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name="private-provider",
            kind="openai_compatible",
            default_model="img-1",
            models=["img-1"],
            model_providers={},
            prices={},
            discovered_models=[],
        )
        session.add(profile)
        await session.commit()
        profile_id = str(profile.id)

    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=second["headers"],
    )
    assert response.status_code == 404


async def _add_profile(
    app,
    user_id,
    *,
    name: str,
    base_url: str | None,
    discovered_models: list[dict],
    image_models: list[str] | None = None,
) -> str:
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            user_id=user_id,
            name=name,
            kind="openai_compatible",
            default_model="img-1",
            models=["img-1"],
            image_models=image_models or [],
            model_providers={},
            prices={},
            base_url=base_url,
            discovered_models=discovered_models,
        )
        session.add(profile)
        await session.commit()
        return str(profile.id)


async def test_image_models_aitunnel_enumerates_all_catalog_models(
    app, client, owner, monkeypatch
) -> None:
    # The AITunnel catalog lists many image models that are NOT in the global
    # config; all of them must show up in /image-models, not just the fallback
    # gpt-image-1/dall-e-3 defaults.
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"img-a": 0.30, "img-b": 0.10, "img-c": 0.20}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="aitunnel-catalog",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    # Priced sorted asc: img-b(0.10), img-c(0.20), img-a(0.30); gpt-image-1
    # unpriced sorts last.
    assert [item["id"] for item in items] == ["img-b", "img-c", "img-a", "gpt-image-1"]
    assert {item["id"]: item["price_rub"] for item in items} == {
        "img-b": 0.10,
        "img-c": 0.20,
        "img-a": 0.30,
        "gpt-image-1": None,
    }


async def test_image_models_aitunnel_profile_empty_discovery_uses_catalog(
    app, client, owner, monkeypatch
) -> None:
    # An AITunnel profile created before discovery has no discovered image
    # models; /image-models must still show real per-image prices from the
    # AITunnel public catalog instead of null (BUG: no price for image models).
    app.state.settings.image_models = ["img-1", "img-2"]
    app.state.settings.ai_prices = {}
    captured: dict = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        captured["called"] = True
        return {"img-1": 0.05, "img-2": 0.10}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="aitunnel-early",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert captured.get("called") is True
    items = response.json()["items"]
    assert [item["id"] for item in items] == ["img-1", "img-2"]
    assert items[0]["price_rub"] == 0.05
    assert items[1]["price_rub"] == 0.10


async def test_image_models_aitunnel_profile_discovered_price_wins(
    app, client, owner, monkeypatch
) -> None:
    # Even for AITunnel, an explicit discovered price_from beats the catalog.
    app.state.settings.image_models = ["img-1"]
    app.state.settings.ai_prices = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"img-1": 0.99}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="aitunnel-discovered",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[
            {"id": "img-1", "category": "images", "price_from": 0.03, "price_to": 0.03}
        ],
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items[0]["price_rub"] == 0.03


async def test_image_models_non_aitunnel_profile_skips_catalog(
    app, client, owner, monkeypatch
) -> None:
    # A non-AITunnel profile must not trigger the public catalog fetch and its
    # unpriced models report null.
    app.state.settings.image_models = ["img-1"]
    app.state.settings.ai_prices = {}
    captured: dict = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        captured["called"] = True
        return {"img-1": 0.05}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="other-provider",
        base_url="https://api.other.example/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert captured.get("called") is None
    items = response.json()["items"]
    assert items[0]["price_rub"] is None


async def test_image_models_aitunnel_catalog_failure_degrades_to_null(
    app, client, owner, monkeypatch
) -> None:
    # A catalog fetch failure drops to {} which degrades to null, never 500.
    app.state.settings.image_models = ["img-1"]
    app.state.settings.ai_prices = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="aitunnel-failing",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    response = await client.get(
        "/api/v1/image-models",
        params={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items[0]["price_rub"] is None


async def test_image_models_without_param_uses_default_provider(
    app, client, owner, monkeypatch
) -> None:
    # An older client that calls /image-models with no provider param must still
    # get the account's default-provider image catalog (not just the 2 global
    # defaults). Regression for "image models missing in the picker".
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"catalog-x": 0.4}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="default-ait",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        user.default_provider_profile_id = uuid.UUID(profile_id)
        await session.commit()

    response = await client.get("/api/v1/image-models", headers=owner["headers"])
    assert response.status_code == 200, response.text
    ids = [item["id"] for item in response.json()["items"]]
    assert "catalog-x" in ids
    assert "gpt-image-1" in ids


# --- PATCH conversation image_model -------------------------------------------


async def test_patch_conversation_persists_image_model(app, client, owner: dict) -> None:
    app.state.settings.image_models = ["gpt-image-1", "dall-e-3"]
    conv = await _create_conversation_via_api(client, owner["headers"])
    conv_id = conv["id"]
    assert conv["image_model"] is None

    response = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"image_model": "gpt-image-1"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["image_model"] == "gpt-image-1"

    # Reads back on a fresh fetch.
    fetched = await client.get(f"/api/v1/conversations/{conv_id}", headers=owner["headers"])
    assert fetched.json()["image_model"] == "gpt-image-1"

    # Unavailable model is rejected.
    bad = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"image_model": "not-in-catalog"},
        headers=owner["headers"],
    )
    assert bad.status_code == 409


async def test_patch_image_model_accepts_profile_catalog_model(
    app, client, owner, monkeypatch
) -> None:
    # A chat on an AITunnel provider must accept an image model that is in the
    # provider catalog (offered by /image-models) even if it is not in
    # settings.image_models (regression: "model is not available" on select).
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {"catalog-img": 0.5}

    monkeypatch.setattr("app.services.conversations.fetch_aitunnel_image_prices", fake_fetch)
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="ait-provider",
        base_url="https://api.aitunnel.ru/v1",
        discovered_models=[],
    )
    conv = await _create_conversation_via_api(client, owner["headers"])
    conv_id = conv["id"]

    set_provider = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert set_provider.status_code == 200, set_provider.text

    response = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"image_model": "catalog-img"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["image_model"] == "catalog-img"


async def test_patch_image_model_accepts_discovered_image_model(app, client, owner) -> None:
    # A profile's discovered images-category model is selectable per chat.
    app.state.settings.image_models = ["gpt-image-1"]
    app.state.settings.ai_prices = {}
    user_id = uuid.UUID(owner["user"]["id"])
    profile_id = await _add_profile(
        app,
        user_id,
        name="discovered-provider",
        base_url="https://api.other.example/v1",
        discovered_models=[
            {"id": "disc-img", "category": "images", "price_from": 0.2, "price_to": 0.2}
        ],
        image_models=["disc-img"],
    )
    conv = await _create_conversation_via_api(client, owner["headers"])
    conv_id = conv["id"]
    set_provider = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"provider_profile_id": profile_id},
        headers=owner["headers"],
    )
    assert set_provider.status_code == 200, set_provider.text
    response = await client.patch(
        f"/api/v1/conversations/{conv_id}",
        json={"image_model": "disc-img"},
        headers=owner["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["image_model"] == "disc-img"


# --- /image-models with an assigned platform provider (managed/trial) ---------


async def _create_platform_provider(app, *, image_models: list[str], models: list[str]):
    from app.core.secrets import encrypt_secret

    key = "test-secret-at-least-32-characters-long"
    provider = PlatformProvider(
        name="platform-img",
        kind="openai_compatible",
        base_url="https://api.aitunnel.ru/v1",
        api_key_encrypted=encrypt_secret("sk-platform-1234", key),
        api_key_hint="1234",
        models=models,
        image_models=image_models,
        video_models=[],
        speech_models=[],
        default_model=models[0],
        default_image_model=image_models[0] if image_models else None,
        prices={},
        enabled=True,
    )
    async with app.state.db.session_factory() as session:
        session.add(provider)
        await session.commit()
        await session.refresh(provider)
        return provider.id


async def _assign_platform(app, user_id: str, *, tier: str, provider_id):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(user_id))
        user.tier = tier
        user.platform_provider_id = provider_id
        await session.commit()


async def test_image_models_managed_user_uses_platform_image_models(
    app, client, owner, monkeypatch
) -> None:
    # A managed/trial user with no own profile and an assigned, enabled platform
    # provider sees that key's image_models in the chat settings picker.
    app.state.settings.image_models = ["global-img"]
    app.state.settings.ai_prices = {"plat-img-b": (0.09, 0.0)}

    async def fake_fetch(**kwargs) -> dict[str, float]:
        return {}

    monkeypatch.setattr("app.api.routes.image_models.fetch_aitunnel_image_prices", fake_fetch)
    second = await register_second_user(client)
    provider_id = await _create_platform_provider(
        app, image_models=["plat-img-a", "plat-img-b"], models=["chat-a"]
    )
    await _assign_platform(app, second["user"]["id"], tier="managed", provider_id=provider_id)

    response = await client.get("/api/v1/image-models", headers=second["headers"])
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    ids = [item["id"] for item in items]
    # Exactly the platform key's image models (priced first), not the global fallback.
    assert sorted(ids) == ["plat-img-a", "plat-img-b"]
    assert ids == ["plat-img-b", "plat-img-a"]
    assert all(item["name"] for item in items)
    by_id = {item["id"]: item for item in items}
    assert by_id["plat-img-b"]["price_rub"] == 0.09


async def test_image_models_byok_unaffected_by_platform_provider(
    app, client, owner, monkeypatch
) -> None:
    # A byok user does not run on a platform key, so no assigned provider and no
    # own profile keeps the global fallback even if a provider is assigned.
    app.state.settings.image_models = ["global-img"]
    second = await register_second_user(client)
    provider_id = await _create_platform_provider(
        app, image_models=["plat-img-a"], models=["chat-a"]
    )
    await _assign_platform(app, second["user"]["id"], tier="byok", provider_id=provider_id)

    response = await client.get("/api/v1/image-models", headers=second["headers"])
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == ["global-img"]


async def test_image_models_managed_user_without_platform_falls_back(
    app, client, owner, monkeypatch
) -> None:
    # A managed user with no assigned platform provider keeps the existing
    # global fallback (no crash, no fabricated platform catalog).
    app.state.settings.image_models = ["global-img"]
    second = await register_second_user(client)
    await _assign_platform(app, second["user"]["id"], tier="managed", provider_id=None)

    response = await client.get("/api/v1/image-models", headers=second["headers"])
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == ["global-img"]


async def test_catalog_models_managed_user_uses_platform_text_models(
    app, client, owner, monkeypatch
) -> None:
    # For catalog category=text a managed user on a platform key sees the key's
    # text models (platform.models), not the global catalog.
    second = await register_second_user(client)

    async def fake_index(**kwargs) -> dict[str, dict]:
        return {}

    monkeypatch.setattr("app.api.routes.catalog_models.fetch_aitunnel_catalog_index", fake_index)
    provider_id = await _create_platform_provider(
        app, image_models=["plat-img-a"], models=["plat-text-a", "plat-text-b"]
    )
    await _assign_platform(app, second["user"]["id"], tier="managed", provider_id=provider_id)

    response = await client.get(
        "/api/v1/catalog-models", params={"category": "text"}, headers=second["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["category"] == "text"
    ids = [item["id"] for item in body["items"]]
    assert ids == ["plat-text-a", "plat-text-b"]
