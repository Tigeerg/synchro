"""Second-pass answer critic with revision (stage 10b, 1.105.0)."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.ai.base import (
    ProviderChunk,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.services.answer_critic import (
    CRITIC_SYSTEM_PROMPT,
    CriticOutcome,
    auto_critique_reason,
    critique_answer,
    parse_critic_response,
)
from app.services.chat import PreparedChat, ToolOutcome, prepare_chat, stream_reply

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _revised_json(
    *,
    verdict: str = "issues",
    issues: list[str] | None = None,
    revised_answer: str = "",
) -> str:
    return json.dumps(
        {
            "verdict": verdict,
            "issues": issues if issues is not None else ["Ошибка"],
            "revised_answer": revised_answer,
        },
        ensure_ascii=False,
    )


class CriticProvider:
    name = "critic-fake"

    def __init__(
        self,
        *,
        stream_text: str = "4",
        stream_input: int = 5,
        stream_output: int = 2,
        stream_cost: float = 0.1,
        critic_text: str | None = None,
        critic_input: int = 7,
        critic_output: int = 3,
        critic_cost: float = 0.2,
        complete_error: Exception | None = None,
        stream_tool_call: ToolCall | None = None,
        stream_empty: bool = False,
    ) -> None:
        self.stream_text = stream_text
        self.stream_input = stream_input
        self.stream_output = stream_output
        self.stream_cost = stream_cost
        self.critic_text = (
            critic_text
            if critic_text is not None
            else _revised_json(revised_answer="4 — это верно.")
        )
        self.critic_input = critic_input
        self.critic_output = critic_output
        self.critic_cost = critic_cost
        self.complete_error = complete_error
        self.stream_tool_call = stream_tool_call
        self.stream_empty = stream_empty
        self.stream_calls: list[str] = []
        self.complete_calls: list[tuple[list[ProviderMessage], str]] = []

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.stream_calls.append(model)
        if self.stream_tool_call is not None and not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self.stream_tool_call,), model=model)
            yield ProviderChunk(input_tokens=1, output_tokens=0, model=model)
            return
        if self.stream_empty:
            return
        yield ProviderChunk(text=self.stream_text, model=model)
        yield ProviderChunk(
            input_tokens=self.stream_input,
            output_tokens=self.stream_output,
            cost_rub=self.stream_cost,
            model=model,
        )

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls.append((list(messages), model))
        if self.complete_error is not None:
            raise self.complete_error
        return ProviderResult(
            text=self.critic_text,
            input_tokens=self.critic_input,
            output_tokens=self.critic_output,
            cost_rub=self.critic_cost,
            model=model,
        )


def test_parse_critic_response_variants() -> None:
    ok = parse_critic_response(_revised_json(verdict="ok", issues=[], revised_answer=""))
    assert ok == CriticOutcome(verdict="ok", issues=(), revised_text=None)
    assert ok is not None and ok.replaces is False

    revised = parse_critic_response(
        "```json\n"
        + _revised_json(issues=["Фактическая ошибка"], revised_answer=" Исправленный ответ ")
        + "\n```"
    )
    assert revised is not None
    assert revised.verdict == "issues"
    assert revised.issues == ("Фактическая ошибка",)
    assert revised.revised_text == "Исправленный ответ"
    assert revised.replaces is True

    text_around = parse_critic_response(
        "Вот результат проверки:\n"
        + _revised_json(issues=["Неточность"], revised_answer="Новый текст")
        + "\nГотово."
    )
    assert text_around is not None
    assert text_around.revised_text == "Новый текст"

    empty_revision = parse_critic_response(_revised_json(issues=["Замечание"], revised_answer="  "))
    assert empty_revision is not None
    assert empty_revision.verdict == "issues"
    assert empty_revision.issues == ("Замечание",)
    assert empty_revision.revised_text is None
    assert empty_revision.replaces is False

    unchanged = parse_critic_response(
        _revised_json(issues=["Замечание"], revised_answer=" Тот же ответ "),
        original_answer="Тот же ответ",
    )
    assert unchanged is not None
    assert unchanged.revised_text is None
    assert unchanged.replaces is False
    assert CriticOutcome("issues", ("x",), "same", source_text="same").replaces is False
    assert CriticOutcome("issues", ("x",), "fixed", source_text="same").replaces is True

    assert parse_critic_response("не JSON") is None
    assert parse_critic_response("{сломано") is None
    assert parse_critic_response(json.dumps({"verdict": "maybe"})) is None
    assert (
        parse_critic_response(
            json.dumps({"verdict": "issues", "issues": "not-a-list", "revised_answer": "x"})
        )
        is None
    )
    assert (
        parse_critic_response(
            json.dumps({"verdict": "issues", "issues": [1], "revised_answer": "x"})
        )
        is None
    )
    assert (
        parse_critic_response(
            json.dumps({"verdict": "issues", "issues": ["x"], "revised_answer": 42})
        )
        is None
    )


async def test_critique_answer_calls_provider_and_returns_usage() -> None:
    provider = CriticProvider(
        critic_text=_revised_json(issues=["Ошибка в расчёте"], revised_answer="Исправлено"),
    )
    outcome, input_tokens, output_tokens, cost_rub = await critique_answer(
        provider,
        Settings(environment="test", ai_provider="mock"),
        "critic-model",
        "Вопрос пользователя",
        "Исходный ответ",
    )

    assert provider.complete_calls
    messages, model = provider.complete_calls[-1]
    assert model == "critic-model"
    assert [message.role for message in messages] == ["system", "user"]
    assert messages[0].content == CRITIC_SYSTEM_PROMPT
    assert messages[1].content == (
        "Вопрос пользователя:\nВопрос пользователя\n\nОтвет для проверки:\nИсходный ответ"
    )
    assert outcome is not None
    assert outcome.verdict == "issues"
    assert outcome.issues == ("Ошибка в расчёте",)
    assert outcome.revised_text == "Исправлено"
    assert outcome.replaces is True
    assert (input_tokens, output_tokens, cost_rub) == (7, 3, 0.2)


async def _create_conversation(
    client: httpx.AsyncClient,
    headers: dict,
    *,
    critic_mode: bool,
) -> str:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["critic_mode"] is False
    conversation_id = body["id"]
    if critic_mode:
        patched = await client.patch(
            f"/api/v1/conversations/{conversation_id}",
            json={"critic_mode": True},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["critic_mode"] is True
    return conversation_id


async def _prepare_turn(
    app,
    client: httpx.AsyncClient,
    owner: dict,
    *,
    critic_mode: bool = True,
    content: str = "Сколько будет 2+2?",
) -> tuple[str, PreparedChat]:
    conversation_id = await _create_conversation(client, owner["headers"], critic_mode=critic_mode)
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content=content),
            allowed_models=["test-model"],
            default_model="test-model",
        )
        return conversation_id, prepared


async def _run_turn(
    app,
    conversation_id: str,
    prepared: PreparedChat,
    provider,
    *,
    branch: ConversationBranch | None = None,
) -> tuple[list, Message | None]:
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        user = await session.get(User, conversation.user_id)
        events = [
            event
            async for event in stream_reply(
                session,
                provider,
                conversation,
                prepared,
                user=user,
                branch=branch,
                settings=app.state.settings,
            )
        ]
        conditions = [
            Message.conversation_id == conversation.id,
            Message.role == MessageRole.assistant,
        ]
        if branch is not None:
            conditions.append(Message.branch_id == branch.id)
        else:
            conditions.append(Message.branch_id.is_(None))
        assistant = await session.scalar(
            select(Message).where(*conditions).order_by(Message.sequence.desc()).limit(1)
        )
        return events, assistant


async def test_critic_replaces_answer_and_adds_usage(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    monkeypatch.setattr(app.state.settings, "critic_model", "critic-model")
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(
        stream_text="4",
        critic_text=_revised_json(
            issues=["Нет пояснения"],
            revised_answer="4 — это верно.",
        ),
    )

    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    kinds = [event.kind for event in events]
    assert "replace" in kinds
    assert "error" not in kinds
    replace = next(event for event in events if event.kind == "replace")
    assert replace.data == {"text": "4 — это верно."}
    assert kinds.index("replace") < kinds.index("done")
    assert events[-1].kind == "done"
    done_usage = events[-1].data["usage"]
    assert done_usage["input_tokens"] == 12
    assert done_usage["output_tokens"] == 5
    assert done_usage["cost_rub"] == pytest.approx(0.3)

    assert provider.complete_calls
    complete_messages, critic_model = provider.complete_calls[-1]
    assert critic_model == "critic-model"
    assert "Сколько будет 2+2?" in complete_messages[1].content
    assert "4" in complete_messages[1].content

    assert assistant is not None
    assert assistant.content == "4 — это верно."
    assert assistant.model == "test-model"
    assert assistant.input_tokens == 12
    assert assistant.output_tokens == 5
    assert float(assistant.cost_rub) == pytest.approx(0.3)


async def test_critic_uses_answering_model_when_critic_model_empty(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    monkeypatch.setattr(app.state.settings, "critic_model", "")
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(critic_text=_revised_json(verdict="ok", issues=[], revised_answer=""))

    await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls
    assert provider.complete_calls[-1][1] == "test-model"


async def test_critic_ok_keeps_answer_without_replace(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(
        stream_text="4",
        critic_text=_revised_json(verdict="ok", issues=[], revised_answer=""),
    )

    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert not any(event.kind == "replace" for event in events)
    assert events[-1].kind == "done"
    assert events[-1].data["usage"]["input_tokens"] == 12
    assert events[-1].data["usage"]["output_tokens"] == 5
    assert events[-1].data["usage"]["cost_rub"] == pytest.approx(0.3)
    assert provider.complete_calls
    assert assistant is not None
    assert assistant.content == "4"
    assert assistant.input_tokens == 12
    assert assistant.output_tokens == 5


async def test_critic_failure_is_fail_open(
    app, client: httpx.AsyncClient, owner: dict, caplog
) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(complete_error=RuntimeError("critic down"))

    with caplog.at_level(logging.WARNING, logger="app.services.chat"):
        events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert not any(event.kind == "replace" for event in events)
    assert not any(event.kind == "error" for event in events)
    assert events[-1].kind == "done"
    assert events[-1].data["usage"]["input_tokens"] == 5
    assert events[-1].data["usage"]["output_tokens"] == 2
    assert events[-1].data["usage"]["cost_rub"] == pytest.approx(0.1)
    assert assistant is not None
    assert assistant.content == "4"
    assert assistant.input_tokens == 5
    assert assistant.output_tokens == 2
    assert any(record.getMessage() == "answer_critic_failed" for record in caplog.records)


async def test_critic_mode_false_does_not_call_complete(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner, critic_mode=False)
    provider = CriticProvider(stream_text="4")

    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert events[-1].kind == "done"
    assert assistant is not None
    assert assistant.content == "4"


async def test_critique_accepts_evidence_block() -> None:
    provider = CriticProvider(critic_text=_revised_json(verdict="ok", issues=[]))
    await critique_answer(
        provider,
        Settings(environment="test", ai_provider="mock"),
        "critic-model",
        "Вопрос",
        "Ответ",
        evidence="Фрагмент документа: факт X.",
    )
    messages, _model = provider.complete_calls[-1]
    assert "Evidence" in messages[1].content
    assert "Фрагмент документа: факт X." in messages[1].content


async def test_final_constraint_repair_runs_for_invalid_answer(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation_id, prepared = await _prepare_turn(
        app, client, owner, critic_mode=False, content="Напиши ровно 3 слова."
    )
    provider = CriticProvider(
        stream_text="это слишком длинный исходный ответ",
        critic_text="один два три",
    )
    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls
    assert any(event.kind == "replace" for event in events)
    assert assistant is not None
    assert assistant.content == "один два три"


def test_auto_critique_reason_selects_complex_answers() -> None:
    assert auto_critique_reason("2+2?", "4") is None
    assert auto_critique_reason("вопрос", "x" * 900) == "long_answer"
    assert auto_critique_reason("вопрос", "```python\n" + "x" * 300 + "\n```") == "code_block"
    assert auto_critique_reason("вопрос", "x" * 450, tool_calls=2) == "tool_work"
    assert auto_critique_reason("вопрос", "x" * 650, research_mode=True) == "research"
    assert (
        auto_critique_reason(
            "вопрос",
            "x" * 900,
            tool_calls=3,
            research_mode=True,
            web_tools=1,
        )
        is None
    )
    assert auto_critique_reason("вопрос", "   ") is None


def _long_answer() -> str:
    return " ".join(
        f"Пункт {index}: проверили расчёт, числа {index * 7} и вывод {index * 11}."
        for index in range(1, 45)
    )


async def test_auto_critic_reviews_long_answer_without_toggle(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    monkeypatch.setattr(app.state.settings, "answer_critic_auto", True)
    conversation_id, prepared = await _prepare_turn(app, client, owner, critic_mode=False)
    long_answer = _long_answer()
    provider = CriticProvider(
        stream_text=long_answer,
        critic_text=_revised_json(
            issues=["Нет финального итога"],
            revised_answer=long_answer + " Итог: 4.",
        ),
    )

    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls
    assert sum(1 for event in events if event.kind == "replace") >= 1
    assert assistant is not None
    assert assistant.content.endswith("Итог: 4.")
    assert events[-1].kind == "done"
    assert events[-1].data["usage"]["cost_rub"] == pytest.approx(0.3)


async def test_auto_critic_skips_web_grounded_answer(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner, critic_mode=False)
    provider = CriticProvider(
        stream_text=_long_answer(),
        stream_tool_call=ToolCall(
            id="web-1",
            name="fetch_url",
            arguments='{"url":"https://www.python.org/downloads/"}',
        ),
    )

    async def fake_execute(*_args, **_kwargs):  # noqa: ANN002, ANN003
        return ToolOutcome(status="ok", content="Python 3.15.3", summary="загружено")

    monkeypatch.setattr("app.services.chat._execute_tool_call", fake_execute)
    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert events[-1].kind == "done"
    assert assistant is not None
    assert assistant.content == _long_answer()


async def test_auto_critic_can_be_disabled(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    monkeypatch.setattr(app.state.settings, "answer_critic_auto", False)
    conversation_id, prepared = await _prepare_turn(app, client, owner, critic_mode=False)
    provider = CriticProvider(stream_text=_long_answer())

    events, _assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert events[-1].kind == "done"


async def test_critic_skipped_for_branch(app, client: httpx.AsyncClient, owner: dict) -> None:
    from app.services.branches import create_branch

    conversation_id = await _create_conversation(client, owner["headers"], critic_mode=True)
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert conversation is not None and user is not None
        parent = Message(
            conversation_id=conversation.id,
            sequence=1,
            role=MessageRole.user,
            content="исходный вопрос",
        )
        session.add(parent)
        await session.commit()
        await session.refresh(parent)
        branch = await create_branch(session, user, conversation, parent.id)
        branch_id = branch.id
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="вопрос в ветке"),
            allowed_models=["test-model"],
            default_model="test-model",
            branch=branch,
        )

    async with app.state.db.session_factory() as session:
        branch_row = await session.get(ConversationBranch, branch_id)
        assert branch_row is not None
        provider = CriticProvider(stream_text="ответ в ветке")
        events, assistant = await _run_turn(
            app, conversation_id, prepared, provider, branch=branch_row
        )

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert assistant is not None
    assert assistant.content == "ответ в ветке"


async def test_critic_skipped_for_pending_confirmation(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(
        stream_tool_call=ToolCall(id="confirm-1", name="probe", arguments="{}")
    )

    async def pending_execute(*_args, **_kwargs):  # noqa: ANN002, ANN003
        return ToolOutcome(
            status="pending",
            content="Нужно подтверждение пользователя.",
            summary="ожидает подтверждения",
            pending_tool_id=uuid.uuid4(),
        )

    monkeypatch.setattr("app.services.chat._execute_tool_call", pending_execute)
    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert any(event.kind == "tool" for event in events)
    assert events[-1].kind == "done"
    assert assistant is not None
    assert assistant.content == "Ожидаю подтверждения действия в интерфейсе."


async def test_critic_skipped_for_empty_answer(app, client: httpx.AsyncClient, owner: dict) -> None:
    conversation_id, prepared = await _prepare_turn(app, client, owner)
    provider = CriticProvider(stream_empty=True)

    events, assistant = await _run_turn(app, conversation_id, prepared, provider)

    assert provider.complete_calls == []
    assert not any(event.kind == "replace" for event in events)
    assert assistant is None
    assert any(
        event.kind == "error" and event.data.get("code") == "empty_response" for event in events
    )


async def test_patch_critic_mode_persists_and_defaults_false(
    client: httpx.AsyncClient, owner: dict
) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    conversation = created.json()
    assert conversation["critic_mode"] is False

    enabled = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"critic_mode": True},
        headers=owner["headers"],
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["critic_mode"] is True

    fetched = await client.get(
        f"/api/v1/conversations/{conversation['id']}", headers=owner["headers"]
    )
    assert fetched.status_code == 200
    assert fetched.json()["critic_mode"] is True

    disabled = await client.patch(
        f"/api/v1/conversations/{conversation['id']}",
        json={"critic_mode": False},
        headers=owner["headers"],
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["critic_mode"] is False


def test_alembic_head_includes_conversation_critic_mode() -> None:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
    heads = script.get_heads()
    assert len(heads) == 1
    chain = {revision.revision for revision in script.iterate_revisions(heads[0], "base")}
    assert "0089_conversation_critic_mode" in chain
    assert "0090_conversation_tool_permissions" in chain
