"""Cheap-to-strong escalation cascade (stage 9a, 1.102.0)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.ai.base import (
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
    ToolCall,
    ToolSpec,
)
from app.services.chat import PreparedChat, prepare_chat, stream_reply
from app.services.routing import RouteDecision, route_model
from app.skills.handlers import SkillResult
from app.skills.registry import Skill


def _settings(**overrides):
    from app.core.config import Settings

    base = {
        "environment": "test",
        "ai_provider": "mock",
        "default_model": "test-model",
        "available_models": "test-model,test-model-2",
    }
    base.update(overrides)
    return Settings(**base)


def _configure(monkeypatch: pytest.MonkeyPatch, app) -> None:
    monkeypatch.setattr(app.state.settings, "auto_routing", True)
    monkeypatch.setattr(app.state.settings, "routing_cheap_model", "cheap-model")
    monkeypatch.setattr(app.state.settings, "routing_strong_model", "strong-model")
    monkeypatch.setattr(app.state.settings, "routing_long_chars", 1500)


async def _create_conversation(
    client: httpx.AsyncClient, headers: dict, *, model: str = "auto"
) -> dict:
    response = await client.post("/api/v1/conversations", json={"model": model}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _prepare(
    app,
    client: httpx.AsyncClient,
    owner: dict,
    *,
    content: str = "короткий вопрос",
    model: str = "auto",
    research_mode: bool = False,
) -> tuple[str, PreparedChat]:
    created = await _create_conversation(
        client,
        owner["headers"],
        model=("auto" if model == "auto" and app.state.settings.auto_routing else "test-model"),
    )
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created["id"]))
        assert conversation is not None
        if research_mode:
            conversation.research_mode = True
            await session.commit()
            await session.refresh(conversation)
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content=content, model=model),
            allowed_models=["cheap-model", "strong-model", "auto"],
            default_model="strong-model",
        )
        if model == "auto" and app.state.settings.auto_routing:
            assert conversation.model == "auto"
        return created["id"], prepared


async def _run_stream(
    app,
    conversation_id: str,
    prepared: PreparedChat,
    provider,
    *,
    branch=None,
):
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
                database=app.state.db,
            )
        ]
        assistant = await session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role == MessageRole.assistant,
            )
            .order_by(Message.sequence.desc())
            .limit(1)
        )
        await session.refresh(conversation)
        return events, assistant, conversation.model


class EscalationProvider:
    def __init__(
        self,
        *,
        strong_text: str = "strong answer",
        strong_fails: bool = False,
        cheap_fails_after_content: bool = False,
        strong_tool_call: ToolCall | None = None,
        fail_models: set[str] | None = None,
    ) -> None:
        self.calls: list[str] = []
        self.strong_text = strong_text
        self.strong_fails = strong_fails
        self.cheap_fails_after_content = cheap_fails_after_content
        self.strong_tool_call = strong_tool_call
        self.fail_models = fail_models

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.calls.append(model)
        if self.fail_models is not None:
            if model in self.fail_models:
                raise ProviderError(f"{model} failed")
        elif model == "cheap-model":
            if self.cheap_fails_after_content:
                yield ProviderChunk(text="partial cheap", model=model)
                raise ProviderError("cheap failed after content")
            raise ProviderError("cheap failed")
        elif model == "strong-model" and self.strong_fails:
            raise ProviderError("strong failed")
        if self.strong_tool_call is not None and not any(item.role == "tool" for item in messages):
            yield ProviderChunk(tool_calls=(self.strong_tool_call,), model=model)
            yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)
            return
        yield ProviderChunk(text=self.strong_text, model=model)
        yield ProviderChunk(input_tokens=4, output_tokens=2, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        return ProviderResult(
            text="## Цель\nok", input_tokens=5, output_tokens=2, cost_rub=0.0, model=model
        )


def test_route_model_fallback_model_for_cheap_and_strong() -> None:
    settings = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="strong",
    )
    conversation = SimpleNamespace(research_mode=False, plan_mode=False, model="current")
    cheap = route_model(
        "auto", ["cheap", "strong"], "strong", conversation, "short", False, settings
    )
    assert cheap == RouteDecision(
        model="cheap",
        task_class="cheap",
        reason="default_cheap",
        fallback_model="strong",
    )
    strong = route_model(
        "auto",
        ["cheap", "strong"],
        "strong",
        SimpleNamespace(research_mode=True, plan_mode=False, model="current"),
        "short",
        False,
        settings,
    )
    assert strong == RouteDecision(
        model="strong", task_class="strong", reason="research_mode", fallback_model=None
    )

    # Strong fallback respects allowed_models and empty settings.
    restricted = _settings(
        auto_routing=True,
        routing_cheap_model="cheap",
        routing_strong_model="",
    )
    decision = route_model(
        "auto",
        ["cheap", "default"],
        "default",
        conversation,
        "short",
        False,
        restricted,
    )
    assert decision is not None
    assert decision.model == "cheap"
    assert decision.fallback_model == "default"
    no_strong_allowed = route_model(
        "auto",
        ["cheap"],
        None,
        conversation,
        "short",
        False,
        restricted,
    )
    assert no_strong_allowed is not None
    assert no_strong_allowed.model == "cheap"
    assert no_strong_allowed.fallback_model == "cheap"


async def test_escalates_cheap_to_strong_before_content(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch, caplog
) -> None:
    _configure(monkeypatch, app)
    conversation_id, prepared = await _prepare(app, client, owner)
    assert prepared.model == "cheap-model"
    assert prepared.routing_class == "cheap"
    assert prepared.routing_fallback_model == "strong-model"

    provider = EscalationProvider()
    with caplog.at_level(logging.WARNING, logger="app.services.chat"):
        events, assistant, conversation_model = await _run_stream(
            app, conversation_id, prepared, provider
        )

    assert provider.calls == ["cheap-model", "strong-model"]
    deltas = [event.data["text"] for event in events if event.kind == "delta"]
    assert deltas == ["strong answer"]
    metas = [event.data["model"] for event in events if event.kind == "meta"]
    assert metas == ["strong-model"]
    done = [event for event in events if event.kind == "done"][-1]
    assert done.data["model"] == "strong-model"
    assert assistant is not None and assistant.model == "strong-model"
    assert conversation_model == "auto"

    records = [r for r in caplog.records if r.getMessage() == "chat_escalated_to_strong"]
    assert records
    record = records[-1]
    assert record.from_model == "cheap-model"
    assert record.to_model == "strong-model"
    assert "короткий" not in str(record.__dict__)


async def test_strong_failure_after_escalation_errors_once(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    conversation_id, prepared = await _prepare(app, client, owner)
    provider = EscalationProvider(strong_fails=True)

    events, assistant, _ = await _run_stream(app, conversation_id, prepared, provider)

    assert provider.calls == ["cheap-model", "strong-model"]
    assert assistant is None
    assert not any(event.kind == "delta" for event in events)
    assert events[-1].kind == "error"
    assert events[-1].data["code"] == "provider_error"


async def test_error_after_content_on_cheap_does_not_escalate(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    conversation_id, prepared = await _prepare(app, client, owner)
    provider = EscalationProvider(cheap_fails_after_content=True)

    events, assistant, _ = await _run_stream(app, conversation_id, prepared, provider)

    assert provider.calls == ["cheap-model"]
    assert assistant is None
    assert any(event.kind == "delta" for event in events)
    assert events[-1].kind == "error"
    assert events[-1].data["code"] == "provider_error"


class ContextLengthProvider:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.complete_calls = 0

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:
        self.calls.append(model)
        if len(self.calls) == 1:
            raise ProviderError("input too many tokens, maximum context length exceeded")
        yield ProviderChunk(text="recovered cheap", model=model)
        yield ProviderChunk(input_tokens=2, output_tokens=1, model=model)

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls += 1
        return ProviderResult(
            text="## Цель\nсжать",
            input_tokens=10,
            output_tokens=4,
            cost_rub=0.0,
            model=model,
        )


async def test_context_length_error_uses_compaction_not_escalation(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    monkeypatch.setattr(app.state.settings, "compaction_auto", True)
    monkeypatch.setattr(app.state.settings, "compaction_keep_tokens", 100)

    created = await _create_conversation(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created["id"]))
        assert conversation is not None
        for index in range(10):
            session.add(
                Message(
                    conversation_id=conversation.id,
                    sequence=index + 1,
                    role=MessageRole.user if index % 2 == 0 else MessageRole.assistant,
                    content="D" * 420,
                )
            )
        await session.commit()
        prepared = await prepare_chat(
            session,
            app.state.settings,
            conversation,
            ChatRequest(content="короткий вопрос", model="auto"),
            allowed_models=["cheap-model", "strong-model"],
            default_model="strong-model",
        )
    assert prepared.model == "cheap-model"

    provider = ContextLengthProvider()
    events, assistant, _ = await _run_stream(app, created["id"], prepared, provider)

    assert provider.calls == ["cheap-model", "cheap-model"]
    assert provider.complete_calls == 1
    assert assistant is not None and assistant.model == "cheap-model"
    assert [event.data["text"] for event in events if event.kind == "delta"] == ["recovered cheap"]
    assert all(event.kind != "error" for event in events)


async def test_no_escalation_for_explicit_model_or_disabled_routing(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    conversation_id, explicit = await _prepare(app, client, owner, model="cheap-model")
    assert explicit.routing_class is None
    explicit_provider = EscalationProvider(fail_models={"cheap-model"})
    events, assistant, _ = await _run_stream(app, conversation_id, explicit, explicit_provider)
    assert explicit_provider.calls == ["cheap-model"]
    assert assistant is None
    assert events[-1].kind == "error"

    monkeypatch.setattr(app.state.settings, "auto_routing", False)
    conversation_id, unrouted = await _prepare(app, client, owner, model="auto")
    assert unrouted.model == "auto"
    assert unrouted.routing_class is None
    unrouted_provider = EscalationProvider(fail_models={"auto"})
    events2, assistant2, _ = await _run_stream(app, conversation_id, unrouted, unrouted_provider)
    assert unrouted_provider.calls == ["auto"]
    assert assistant2 is None
    assert events2[-1].kind == "error"


async def test_no_escalation_for_strong_class_or_branch(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    conversation_id, strong = await _prepare(app, client, owner, research_mode=True)
    assert strong.model == "strong-model"
    assert strong.routing_class == "strong"
    assert strong.routing_fallback_model is None
    strong_provider = EscalationProvider(strong_fails=True)
    events, assistant, _ = await _run_stream(app, conversation_id, strong, strong_provider)
    assert strong_provider.calls == ["strong-model"]
    assert assistant is None
    assert events[-1].kind == "error"

    conversation_id, cheap = await _prepare(app, client, owner)
    branch = SimpleNamespace(id=uuid.uuid4())
    branch_provider = EscalationProvider()
    events2, assistant2, _ = await _run_stream(
        app, conversation_id, cheap, branch_provider, branch=branch
    )
    assert branch_provider.calls == ["cheap-model"]
    assert assistant2 is None
    assert events2[-1].kind == "error"


async def test_branch_from_auto_chat_gets_concrete_model_and_stays_auto(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    from app.services.branches import create_branch

    _configure(monkeypatch, app)
    created = await _create_conversation(client, owner["headers"], model="auto")
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(created["id"]))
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
            ChatRequest(content="короткий вопрос"),
            allowed_models=["cheap-model", "strong-model"],
            default_model="strong-model",
            branch=branch,
        )
        assert prepared.model == "cheap-model"
        assert conversation.model == "auto"
        assert branch_id is not None

    async with app.state.db.session_factory() as session:
        branch_row = await session.get(ConversationBranch, branch_id)
        assert branch_row is not None
        provider = EscalationProvider(fail_models=set())
        events, assistant, conversation_model = await _run_stream(
            app, created["id"], prepared, provider, branch=branch_row
        )

    assert provider.calls == ["cheap-model"]
    assert assistant is not None and assistant.model == "cheap-model"
    assert conversation_model == "auto"
    assert events[-1].kind == "done"
    assert events[-1].data["model"] == "cheap-model"


async def test_after_escalation_tool_rounds_use_strong_model(
    app, client: httpx.AsyncClient, owner: dict, monkeypatch
) -> None:
    _configure(monkeypatch, app)
    executed: list[str] = []

    async def handler(context, arguments):  # noqa: ANN001
        executed.append("probe")
        return SkillResult(summary="probe ok", payload={})

    probe = Skill(
        key="probe",
        name="Probe",
        description="Probe skill",
        danger="safe",
        input_schema={"type": "object", "properties": {}},
    )
    monkeypatch.setattr("app.services.chat.skills_for_agent", lambda agent_key: (probe,))
    monkeypatch.setattr("app.services.chat.get_handler", lambda key: handler)

    conversation_id, prepared = await _prepare(app, client, owner)
    provider = EscalationProvider(
        strong_text="final strong answer",
        strong_tool_call=ToolCall(id="probe-1", name="probe", arguments="{}"),
    )
    events, assistant, conversation_model = await _run_stream(
        app, conversation_id, prepared, provider
    )

    assert provider.calls == ["cheap-model", "strong-model", "strong-model"]
    assert executed == ["probe"]
    assert assistant is not None
    assert assistant.model == "strong-model"
    assert conversation_model == "auto"
    assert [event.data["text"] for event in events if event.kind == "delta"] == [
        "final strong answer"
    ]
    assert events[-1].kind == "done"
    assert events[-1].data["model"] == "strong-model"
