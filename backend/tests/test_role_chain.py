"""Role chain: isolated-context orchestration (Куратор → Исполнитель → Ревьюер)."""

from __future__ import annotations

import uuid

import httpx

from app.models.chat import Conversation
from app.services.ai.base import ProviderResult, ToolCall
from app.services.role_chain import _role_skills, run_role_chain


def _conversation(owner_id: str, model: str = "test-model") -> Conversation:
    return Conversation(user_id=uuid.UUID(owner_id), model=model, agent_key="curator")


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls.append((model, [m.content for m in messages]))
        return ProviderResult(
            text=f"result-{len(self.calls)}",
            input_tokens=1,
            output_tokens=1,
            cost_rub=0.0,
            model=model,
        )

    async def stream(self, messages, model, tools=()):  # pragma: no cover
        yield  # pragma: no cover


async def test_role_chain_runs_roles_with_isolated_context(app, owner: dict) -> None:
    conversation = _conversation(owner["user"]["id"])
    provider = FakeProvider()
    async with app.state.db.session_factory() as session:
        events = [
            event
            async for event in run_role_chain(
                session,
                provider,
                app.state.settings,
                None,  # type: ignore[arg-type]
                conversation,
                "Собери отчёт",
                ["curator", "reviewer"],
                persist=False,
            )
        ]

    kinds = [event.kind for event in events]
    assert kinds[0] == "role_start"
    assert kinds[-1] == "done"
    assert [event.role for event in events if event.kind == "role_start"] == [
        "curator",
        "reviewer",
    ]
    # Two isolated completion calls, each with a system prompt + one user message.
    assert len(provider.calls) == 2
    first_prompt = provider.calls[0][1][-1]
    assert "Собери отчёт" in first_prompt
    # The second role sees the first role's result, not the whole dialog.
    second_prompt = provider.calls[1][1][-1]
    assert "result-1" in second_prompt
    assert events[-1].text == "result-2"


async def test_role_chain_rejects_unknown_role(app, owner: dict) -> None:
    conversation = _conversation(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        events = [
            event
            async for event in run_role_chain(
                session,
                FakeProvider(),
                app.state.settings,
                None,  # type: ignore[arg-type]
                conversation,
                "x",
                ["does-not-exist"],
                persist=False,
            )
        ]
    assert events[-1].kind == "error"


class ToolThenTextProvider:
    name = "tool-then-text"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls += 1
        if self.calls == 1:
            return ProviderResult(
                text="",
                input_tokens=1,
                output_tokens=1,
                cost_rub=0.0,
                model=model,
                tool_calls=(ToolCall(id="t1", name="get_current_time", arguments="{}"),),
            )
        return ProviderResult(
            text="Итог цепочки", input_tokens=1, output_tokens=1, cost_rub=0.0, model=model
        )


async def test_role_chain_executes_safe_tool(app, client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    from app.models.user import User

    provider = ToolThenTextProvider()
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created.json()["id"]))
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        events = [
            event
            async for event in run_role_chain(
                session,
                provider,
                app.state.settings,
                user,
                conversation,
                "Который час?",
                ["curator"],
                persist=False,
            )
        ]
    assert provider.calls == 2  # tool call round + final answer round
    assert events[-1].kind == "done"
    assert events[-1].text == "Итог цепочки"


def test_researcher_role_has_web_search_and_fetch() -> None:
    keys = set(_role_skills("researcher"))
    assert {"web_search", "fetch_url"} <= keys


class ToolLoopExhaustedProvider:
    name = "tool-loop-exhausted"

    def __init__(self) -> None:
        self.calls = 0
        self.tools_per_call: list[int] = []

    async def complete(self, messages, model, tools=()):  # noqa: ANN001
        self.calls += 1
        self.tools_per_call.append(len(tools))
        if self.calls <= 3:
            return ProviderResult(
                text="",
                input_tokens=1,
                output_tokens=1,
                cost_rub=0.0,
                model=model,
                tool_calls=(
                    ToolCall(id=f"t{self.calls}", name="get_current_time", arguments="{}"),
                ),
            )
        return ProviderResult(
            text="Итог после лимита инструментов",
            input_tokens=1,
            output_tokens=1,
            cost_rub=0.0,
            model=model,
        )


async def test_role_chain_forces_final_answer_after_tool_rounds(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    from app.models.user import User

    provider = ToolLoopExhaustedProvider()
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created.json()["id"]))
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        events = [
            event
            async for event in run_role_chain(
                session,
                provider,
                app.state.settings,
                user,
                conversation,
                "Собери факты",
                ["researcher"],
                persist=False,
            )
        ]
    assert provider.calls == 4  # 3 tool rounds + 1 forced final answer
    assert provider.tools_per_call[-1] == 0
    assert events[-1].kind == "done"
    assert events[-1].text == "Итог после лимита инструментов"


async def test_role_chain_persists_messages(app, client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    from sqlalchemy import select

    from app.models.chat import Message
    from app.models.user import User

    conversation_id = uuid.UUID(created.json()["id"])
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        events = [
            event
            async for event in run_role_chain(
                session,
                FakeProvider(),
                app.state.settings,
                user,
                conversation,
                "Сделай отчёт",
                ["curator"],
            )
        ]
        assert events[-1].kind == "done"
        assert events[-1].message_id
        rows = (
            await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.sequence)
            )
        ).all()
    assert [row.role.value for row in rows] == ["user", "assistant"]
    assert rows[1].content == "result-1"


async def test_subagent_stream_writes_branch(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    conversation_id = created.json()["id"]
    await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/stream",
        json={"content": "стартовое сообщение"},
        headers=owner["headers"],
    )
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/subagents/stream",
        json={"task": "Проверь отчёт", "role": "curator"},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert "event: meta" in response.text
    branches = await client.get(
        f"/api/v1/conversations/{conversation_id}/branches", headers=owner["headers"]
    )
    items = branches.json()["items"]
    assert len(items) == 1
    assert items[0]["message_count"] >= 1
    assert items[0]["run_status"] in {"running", "done"}


async def test_chain_stream_endpoint(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/chain/stream",
        json={"task": "Сделай что-нибудь", "roles": ["curator"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert "event:" in response.text


async def test_role_chain_stops_between_roles(app, owner: dict) -> None:
    conversation = _conversation(owner["user"]["id"])
    provider = FakeProvider()
    async with app.state.db.session_factory() as session:
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        calls = {"n": 0}

        async def should_stop() -> bool:
            calls["n"] += 1
            return calls["n"] > 1  # run the first role, stop before the second

        events = [
            event
            async for event in run_role_chain(
                session,
                provider,
                app.state.settings,
                None,  # type: ignore[arg-type]
                conversation,
                "Собери отчёт",
                ["curator", "reviewer"],
                persist=False,
                should_stop=should_stop,
            )
        ]

    kinds = [event.kind for event in events]
    assert "cancelled" in kinds
    assert "done" not in kinds
    # Only the first role actually ran.
    assert len(provider.calls) == 1
