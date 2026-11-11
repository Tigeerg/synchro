from __future__ import annotations

import uuid

import httpx
import pytest

from app.models.chat import Conversation, FlowNote, Message, MessageRole
from app.models.workspace import WorkspaceFile
from app.services.chat import build_attachments_context, build_project_rules_context
from app.services.context_window import _tokens
from app.services.memory import build_context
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

    system_chars = sum(len(m.content) for m in messages if m.role == "system")
    recent_chars = sum(len(m.content) for m in messages if m.role != "system")
    async with app.state.db.session_factory() as session:
        conv = await session.get(Conversation, cid)
        attachments_chars = len(await build_attachments_context(session, conv, app.state.settings))
        rules_chars = len(await build_project_rules_context(session, conv, app.state.settings))

    data = await _fetch(client, owner["headers"], conversation["id"])
    assert data["used_tokens"] == sum(
        [
            _tokens(system_chars),
            _tokens(recent_chars),
            _tokens(attachments_chars),
            _tokens(rules_chars),
        ]
    )
    # Without a project/attachment there is no rules/attachments block.
    assert data["parts"]["rules"] == 0
    assert data["parts"]["attachments"] == 0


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
