from __future__ import annotations

import uuid

import httpx
import pytest

from app.models.chat import Conversation, FlowNote, Message, MessageRole
from app.models.workspace import WorkspaceFile
from app.services.chat import (
    _append_platform_hints,
    _recent_tool_context,
    build_attachments_context,
    build_project_rules_context,
)
from app.services.context_compaction import should_compact
from app.services.context_window import estimate_conversation_context
from app.services.memory import build_context
from app.services.token_estimate import estimate_tokens
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation

TEXT_BYTES = b"plain attachment text for the context estimator"
FILE_NAME = "note.txt"

CONTEXT_PARTS = {"system", "memory", "recent", "attachments", "rules"}
CONTEXT_ENDPOINT = "/api/v1/conversations/{}/context"


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _create(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    payload: dict = {"model": "test-model"}
    payload.update(overrides)
    response = await client.post("/api/v1/conversations", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _add_messages(app, conversation_id: uuid.UUID, count: int, chars: int = 100) -> None:
    async with app.state.db.session_factory() as session:
        for index in range(1, count + 1):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user if index % 2 else MessageRole.assistant,
                    content=("m" * chars) + str(index),
                )
            )
        await session.commit()


async def _fetch(client: httpx.AsyncClient, headers: dict, conversation_id: str) -> dict:
    response = await client.get(CONTEXT_ENDPOINT.format(conversation_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _set_conversation(app, conversation_id: str, **fields) -> None:
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conv is not None
        for key, value in fields.items():
            setattr(conv, key, value)
        await session.commit()


async def test_context_endpoint_reports_parts_and_percent(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await _create(client, owner["headers"])
    await _add_messages(app, uuid.UUID(conversation["id"]), count=8, chars=200)

    data = await _fetch(client, owner["headers"], conversation["id"])

    assert data["model"] == "test-model"
    assert set(data.keys()) == {
        "model",
        "used_tokens",
        "limit_tokens",
        "percent",
        "parts",
    }
    assert set(data["parts"].keys()) == CONTEXT_PARTS
    # Sum of the parts is exactly what the server will send next turn.
    assert data["used_tokens"] == sum(data["parts"].values())
    assert data["used_tokens"] > 0
    # percent = used / limit * 100 rounded to 0.1 (unknown model -> default window).
    assert data["limit_tokens"] == 32768
    assert data["percent"] == round(data["used_tokens"] / data["limit_tokens"] * 100, 1)


async def test_context_matches_actual_builder_output(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """Estimate mirrors what build_context/build_project_rules would really send."""
    conversation = await _create(client, owner["headers"])
    await _add_messages(app, uuid.UUID(conversation["id"]), count=3, chars=120)

    cid = uuid.UUID(conversation["id"])
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        assert conv is not None
        messages = await build_context(session, conv, app.state.settings)
        hint_messages: list = []
        _append_platform_hints(hint_messages, app.state.settings)
        tools_context = await _recent_tool_context(
            session, conv, app.state.settings, branch_id=None
        )
        attachments_text = await build_attachments_context(session, conv, app.state.settings)
        rules_text = await build_project_rules_context(session, conv, app.state.settings)

    system_parts = [messages[0].content, *(item.content for item in hint_messages)]
    memory_parts = [
        *(m.content for index, m in enumerate(messages) if index > 0 and m.role == "system"),
        *([tools_context] if tools_context else []),
    ]
    recent_parts = [m.content for m in messages if m.role != "system"]
    expected = {
        "system": sum(estimate_tokens(text) for text in system_parts),
        "memory": sum(estimate_tokens(text) for text in memory_parts),
        "recent": sum(estimate_tokens(text) for text in recent_parts),
        "attachments": estimate_tokens(attachments_text) if attachments_text else 0,
        "rules": estimate_tokens(rules_text) if rules_text else 0,
    }

    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["used_tokens"] == sum(expected.values())
    assert data["parts"]["system"] == expected["system"]
    assert data["parts"]["recent"] == expected["recent"]
    # Without a project/attachment there is no rules/attachments block.
    assert data["parts"]["rules"] == 0
    assert data["parts"]["attachments"] == 0


def test_language_aware_token_estimate() -> None:
    assert estimate_tokens("") == 0
    # Cyrillic is ~2.5 chars/token, ASCII ~4 chars/token.
    assert estimate_tokens("я" * 100) == 40
    assert estimate_tokens("a" * 100) == 25
    assert estimate_tokens("привет мир") > estimate_tokens("hello world")


async def test_empty_chat_reports_zero_tokens(client: httpx.AsyncClient, owner: dict) -> None:
    conversation = await _create(client, owner["headers"])
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["used_tokens"] == 0
    assert data["percent"] == 0.0
    assert all(value == 0 for value in data["parts"].values())


async def test_foreign_conversation_context_is_404(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await _create(client, owner["headers"])
    await _add_messages(app, uuid.UUID(conversation["id"]), count=2)
    other = await register_second_user(client)
    response = await client.get(
        CONTEXT_ENDPOINT.format(conversation["id"]), headers=other["headers"]
    )
    assert response.status_code == 404


async def test_known_model_uses_its_window(client: httpx.AsyncClient, owner: dict, app) -> None:
    conversation = await _create(client, owner["headers"])
    cid = uuid.UUID(conversation["id"])
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        conv.model = "deepseek-v4-flash"
        await session.commit()
    await _add_messages(app, cid, count=2)
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["model"] == "deepseek-v4-flash"
    assert data["limit_tokens"] == 1_000_000


async def test_prefix_variant_uses_family_window(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    conversation = await _create(client, owner["headers"])
    cid = uuid.UUID(conversation["id"])
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        conv.model = "deepseek-v4-flash-0731"
        await session.commit()
    data = await _fetch(client, owner["headers"], conversation["id"])
    # No messages but the window still reflects the model family.
    assert data["limit_tokens"] == 1_000_000


async def test_profile_context_windows_override_global_limit(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """The conversation's provider profile can override the global window."""
    from app.models.provider_profile import ProviderProfile

    profile_id = uuid.uuid4()
    async with app.state.db.session_factory() as session:
        session.add(
            ProviderProfile(
                id=profile_id,
                user_id=uuid.UUID(owner["user"]["id"]),
                name="Big Window",
                kind="openai_compatible",
                base_url="https://api.example.test/v1",
                models=["deepseek-v4-flash-0731"],
                default_model="deepseek-v4-flash-0731",
                model_context_windows={"deepseek-v4-flash-0731": 500_000},
                enabled=True,
            )
        )
        await session.commit()

    conversation = await _create(client, owner["headers"])
    cid = uuid.UUID(conversation["id"])
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        assert conv is not None
        conv.provider_profile_id = profile_id
        conv.model = "deepseek-v4-flash-0731"
        await session.commit()
    await _add_messages(app, cid, count=2)

    data = await _fetch(client, owner["headers"], conversation["id"])
    # Profile's exact entry beats the global deepseek- 1M family default.
    assert data["limit_tokens"] == 500_000


async def test_no_profile_uses_family_default(client: httpx.AsyncClient, owner: dict, app) -> None:
    conversation = await _create(client, owner["headers"])
    cid = uuid.UUID(conversation["id"])
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        assert conv is not None
        conv.model = "gemini-3.8-flash"
        await session.commit()
    await _add_messages(app, cid, count=2)
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == 1_000_000


async def test_flow_context_counts_notes_and_grows(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    response = await client.get("/api/v1/flow", headers=owner["headers"])
    assert response.status_code == 200, response.text
    flow = response.json()
    cid = uuid.UUID(flow["id"])

    await client.patch(
        f"/api/v1/conversations/{flow['id']}",
        json={"style": "brief"},
        headers=owner["headers"],
    )
    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=cid,
                sequence=1,
                role=MessageRole.user,
                content="Ask me a question",
            )
        )
        session.add(
            FlowNote(
                user_id=uuid.UUID(owner["user"]["id"]),
                conversation_id=cid,
                content="User prefers concise answers",
            )
        )
        await session.commit()

    first = await _fetch(client, owner["headers"], flow["id"])
    assert first["used_tokens"] > 0
    assert first["parts"]["memory"] > 0  # Flow notes + style instruction counted

    async with app.state.db.session_factory() as session:
        session.add(
            FlowNote(
                user_id=uuid.UUID(owner["user"]["id"]),
                conversation_id=cid,
                content="y" * 800,
            )
        )
        await session.commit()

    grown = await _fetch(client, owner["headers"], flow["id"])
    assert grown["parts"]["memory"] > first["parts"]["memory"]
    assert grown["used_tokens"] >= first["used_tokens"]


async def test_attachments_and_rules_reflected_in_parts(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"], instructions="Rule A")
    conversation = await create_project_conversation(client, owner["headers"], project["id"])
    await _add_messages(app, uuid.UUID(conversation["id"]), count=2, chars=50)

    files = {"file": (FILE_NAME, TEXT_BYTES, "text/plain")}
    uploaded = await client.post(
        f"/api/v1/projects/{project['id']}/files", files=files, headers=owner["headers"]
    )
    assert uploaded.status_code == 201, uploaded.text
    file_row = uploaded.json()
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, uuid.UUID(file_row["id"]))
        row.extract_status = "ready"
        row.extracted_text = "attachment text that should be measured"
        row.extract_meta = {}
        await session.commit()
    attached = await client.post(
        f"/api/v1/conversations/{conversation['id']}/attachments",
        json={"file_id": file_row["id"]},
        headers=owner["headers"],
    )
    assert attached.status_code == 201, attached.text

    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["used_tokens"] > 0
    assert data["parts"]["rules"] > 0
    assert data["parts"]["attachments"] > 0
    assert data["used_tokens"] == sum(data["parts"].values())


async def test_context_window_priority_chain_profile_global_catalog_default(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models.provider_profile import ProviderProfile
    from app.schemas.provider_profiles import DiscoveredModel
    from app.services import models_catalog
    from app.services.models_catalog import ModelLimits
    from app.services.provider_models import _merge_discovered_windows

    profile_id = uuid.uuid4()
    async with app.state.db.session_factory() as session:
        profile = ProviderProfile(
            id=profile_id,
            user_id=uuid.UUID(owner["user"]["id"]),
            name="Discovered window",
            kind="openai_compatible",
            base_url="https://api.example.test/v1",
            models=["chain-model"],
            default_model="chain-model",
            model_context_windows={},
            enabled=True,
        )
        # Same merge used after provider discovery persists context_length.
        _merge_discovered_windows(
            profile, [DiscoveredModel(id="chain-model", context_length=123_456)]
        )
        assert profile.model_context_windows == {"chain-model": 123_456}
        session.add(profile)
        await session.commit()

    conversation = await _create(client, owner["headers"])
    cid = uuid.UUID(conversation["id"])
    await _set_conversation(
        app, conversation["id"], model="chain-model", provider_profile_id=profile_id
    )
    await _add_messages(app, cid, count=4, chars=200)

    monkeypatch.setattr(app.state.settings, "model_context_windows", {"chain-model": 1_000_000})
    monkeypatch.setattr(app.state.settings, "context_buffer_min_tokens", 0)
    catalog_calls: list[str] = []
    catalog_state: dict[str, object] = {"context": 500_000, "error": False}

    async def fake_model_limits(model_id: str):
        catalog_calls.append(model_id)
        if catalog_state["error"]:
            raise RuntimeError("models.dev unavailable")
        context = catalog_state["context"]
        return ModelLimits(context=context) if context is not None else None

    monkeypatch.setattr(models_catalog, "model_limits", fake_model_limits)

    # 1. Profile (discovered context_length) wins over global and models.dev.
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == 123_456
    assert catalog_calls == []
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        assert conv is not None
        estimate = await estimate_conversation_context(session, conv, app.state.settings)
    assert estimate.limit_tokens == data["limit_tokens"]
    assert estimate.used_tokens == data["used_tokens"]
    assert should_compact(estimate.used_tokens, estimate.limit_tokens, app.state.settings) == (
        should_compact(data["used_tokens"], data["limit_tokens"], app.state.settings)
    )

    # 2. Changing the profile value changes the limit immediately.
    async with app.state.db.session_factory() as session:
        profile_row = await session.get(ProviderProfile, profile_id)
        assert profile_row is not None
        profile_row.model_context_windows = {"chain-model": 32768}
        await session.commit()
    data = await _fetch(client, owner["headers"], conversation["id"])
    # Explicit profile value equal to the safe default must not fall into the
    # models.dev branch (the old default-equality check did exactly that).
    assert data["limit_tokens"] == 32768
    assert catalog_calls == []

    # 3. Clearing the profile value falls through to the global config.
    async with app.state.db.session_factory() as session:
        profile_row = await session.get(ProviderProfile, profile_id)
        assert profile_row is not None
        profile_row.model_context_windows = {}
        await session.commit()
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == 1_000_000
    assert catalog_calls == []

    # 4. Without profile/global window the models.dev catalog is used.
    await _set_conversation(app, conversation["id"], provider_profile_id=None)
    monkeypatch.setattr(app.state.settings, "model_context_windows", {})
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == 500_000
    assert catalog_calls == ["chain-model"]

    # 5. Unavailable catalog or unknown model -> safe default, no exception.
    await _set_conversation(app, conversation["id"], model="broken-model")
    catalog_state["error"] = True
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == app.state.settings.default_context_window
    assert catalog_calls == ["chain-model", "broken-model"]

    catalog_state["error"] = False
    catalog_state["context"] = None
    await _set_conversation(app, conversation["id"], model="unknown-model")
    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["limit_tokens"] == app.state.settings.default_context_window
    assert catalog_calls == ["chain-model", "broken-model", "unknown-model"]


async def test_zero_window_falls_through_and_tiny_window_indicator_is_safe(
    client: httpx.AsyncClient, owner: dict, app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import models_catalog

    async def no_catalog(model_id: str):
        return None

    monkeypatch.setattr(models_catalog, "model_limits", no_catalog)
    monkeypatch.setattr(
        app.state.settings,
        "model_context_windows",
        {"zero-model": 0, "tiny-model": 100, "tiny-": -5},
    )

    zero = await _create(client, owner["headers"])
    zero_id = uuid.UUID(zero["id"])
    await _set_conversation(app, zero["id"], model="zero-model")
    await _add_messages(app, zero_id, count=2, chars=200)
    zero_data = await _fetch(client, owner["headers"], zero["id"])
    # Non-positive entries are ignored, so the safe default applies.
    assert zero_data["limit_tokens"] == app.state.settings.default_context_window
    assert zero_data["percent"] == round(
        zero_data["used_tokens"] / zero_data["limit_tokens"] * 100, 1
    )

    tiny = await _create(client, owner["headers"])
    tiny_id = uuid.UUID(tiny["id"])
    await _set_conversation(app, tiny["id"], model="tiny-model")
    await _add_messages(app, tiny_id, count=2, chars=200)
    tiny_data = await _fetch(client, owner["headers"], tiny["id"])
    assert tiny_data["limit_tokens"] == 100
    assert tiny_data["used_tokens"] > 0
    assert tiny_data["percent"] == round(
        tiny_data["used_tokens"] / tiny_data["limit_tokens"] * 100, 1
    )
    # A window below context_buffer_min_tokens still never crashes compaction.
    assert should_compact(0, tiny_data["limit_tokens"], app.state.settings) is False
    assert should_compact(1, tiny_data["limit_tokens"], app.state.settings) is True
