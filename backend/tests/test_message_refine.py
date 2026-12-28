"""Explicit message actions: check with the critic and rewrite."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import httpx

from app.models.chat import Conversation, Message, MessageRole
from app.services.ai.base import ProviderChunk, ProviderMessage, ProviderResult, ToolSpec
from tests.conftest import register_second_user


class RefineProvider:
    name = "refine-fake"

    def __init__(self, text: str) -> None:
        self.text = text
        self.complete_calls: list[tuple[list[ProviderMessage], str]] = []

    async def stream(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> AsyncIterator[ProviderChunk]:  # pragma: no cover - not used
        raise AssertionError("stream is not used by refine")
        yield ProviderChunk()  # pragma: no cover

    async def complete(
        self,
        messages: list[ProviderMessage],
        model: str,
        tools: tuple[ToolSpec, ...] = (),
    ) -> ProviderResult:
        self.complete_calls.append((list(messages), model))
        return ProviderResult(
            text=self.text,
            input_tokens=11,
            output_tokens=7,
            cost_rub=0.12,
            model=model,
        )


async def _create_exchange(
    app, client: httpx.AsyncClient, owner: dict, *, question: str = "Сколько будет 2+2?"
) -> tuple[str, uuid.UUID, uuid.UUID]:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    conversation_id = created.json()["id"]
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, uuid.UUID(conversation_id))
        assert conversation is not None
        user_message = Message(
            conversation_id=conversation.id,
            sequence=1,
            role=MessageRole.user,
            content=question,
        )
        assistant_message = Message(
            conversation_id=conversation.id,
            sequence=2,
            role=MessageRole.assistant,
            content="4",
            model="test-model",
            input_tokens=5,
            output_tokens=2,
            cost_rub=0.1,
            parts=[{"type": "text", "text": "4"}],
        )
        session.add_all([user_message, assistant_message])
        await session.commit()
        await session.refresh(assistant_message)
        return conversation_id, user_message.id, assistant_message.id


async def test_refine_check_replaces_answer_and_updates_usage(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation_id, _user_id, assistant_id = await _create_exchange(app, client, owner)
    provider = RefineProvider(
        json.dumps(
            {
                "verdict": "issues",
                "issues": ["Нет пояснения"],
                "revised_answer": "4 — это верно.",
            },
            ensure_ascii=False,
        )
    )
    app.state.provider = provider
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{assistant_id}/refine",
        json={"mode": "check"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True
    assert body["content"] == "4 — это верно."
    assert body["issues"] == ["Нет пояснения"]
    assert body["usage"] == {"input_tokens": 11, "output_tokens": 7, "cost_rub": 0.12}
    assert provider.complete_calls

    messages = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=headers
    )
    assistant = [item for item in messages.json()["items"] if item["role"] == "assistant"][-1]
    assert assistant["content"] == "4 — это верно."
    assert assistant["input_tokens"] == 16
    assert assistant["output_tokens"] == 9
    assert assistant["parts"][-1]["text"] == "4 — это верно."


async def test_refine_rewrite_returns_new_text(app, client: httpx.AsyncClient, owner: dict) -> None:
    headers = owner["headers"]
    conversation_id, _user_id, assistant_id = await _create_exchange(app, client, owner)
    provider = RefineProvider("Четыре — это правильный ответ.")
    app.state.provider = provider
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{assistant_id}/refine",
        json={"mode": "rewrite"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True
    assert body["content"] == "Четыре — это правильный ответ."
    assert body["issues"] == []
    assert provider.complete_calls
    system_prompt = provider.complete_calls[0][0][0].content
    assert "ограничения" in system_prompt


async def test_refine_rejects_revision_violating_question_constraints(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    headers = owner["headers"]
    conversation_id, _user_id, assistant_id = await _create_exchange(
        app, client, owner, question="Напиши текст 170–260 слов."
    )
    provider = RefineProvider(
        json.dumps(
            {
                "verdict": "issues",
                "issues": ["Нужно короче"],
                "revised_answer": "Короткий текст.",
            },
            ensure_ascii=False,
        )
    )
    app.state.provider = provider
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{assistant_id}/refine",
        json={"mode": "check"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is False
    assert body["content"] == "4"
    assert any("нарушает ограничения" in issue for issue in body["issues"])


async def test_repair_answer_accepts_valid_candidate_and_rejects_invalid() -> None:
    from app.services.answer_refine import repair_answer

    question = "Напиши ровно 3 слова."
    provider = RefineProvider("один два три")
    outcome = await repair_answer(
        provider, None, "test-model", question, "слишком длинный исходный ответ", ["объём"]
    )
    assert outcome.changed is True
    assert outcome.content == "один два три"
    assert outcome.remaining_violations == ()
    assert outcome.input_tokens == 11
    assert outcome.output_tokens == 7

    bad_provider = RefineProvider("всё ещё слишком длинный ответ")
    bad = await repair_answer(
        bad_provider, None, "test-model", question, "исходный ответ", ["объём"]
    )
    assert bad.changed is False
    assert bad.content == "исходный ответ"
    assert bad.remaining_violations


async def test_refine_is_owner_scoped_and_checks_message_role(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    conversation_id, user_id, assistant_id = await _create_exchange(app, client, owner)
    other = await register_second_user(client)
    foreign = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{assistant_id}/refine",
        json={"mode": "rewrite"},
        headers=other["headers"],
    )
    assert foreign.status_code == 404
    user_role = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{user_id}/refine",
        json={"mode": "rewrite"},
        headers=owner["headers"],
    )
    assert user_role.status_code == 404
    missing = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages/{uuid.uuid4()}/refine",
        json={"mode": "rewrite"},
        headers=owner["headers"],
    )
    assert missing.status_code == 404
