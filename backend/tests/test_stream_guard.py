"""Focused regression tests for the stream repetition guard (2.7.2)."""

from __future__ import annotations

import uuid

import httpx

from app.services.ai.base import ProviderChunk
from app.services.stream_guard import RepetitionGuard, find_repetition_cut


def test_normal_answer_and_markdown_are_not_flagged() -> None:
    text = (
        "Вот расчёт:\n\n"
        "| Месяц | План | Факт |\n"
        "|---|---:|---:|\n"
        "| Январь | 100 | 90 |\n"
        "| Февраль | 120 | 130 |\n\n"
        "Вывод: отклонение небольшое, план близок к факту."
    )
    assert find_repetition_cut(text) is None


def test_exact_phrase_loop_detected_after_four_copies() -> None:
    phrase = "Пишу. Приветствие. "
    assert find_repetition_cut(phrase * 3) is None
    cut = find_repetition_cut(phrase * 4)
    assert cut == len(phrase)
    assert find_repetition_cut("x" + phrase * 4) == 1 + len(phrase)


def test_line_loop_with_changed_spacing_or_case_is_detected() -> None:
    text = "Готово\nготово  \nГОТОВО\nГотово\n"
    cut = find_repetition_cut(text)
    assert cut is not None
    assert text[:cut].strip().lower() == "готово"


def test_short_units_require_more_copies() -> None:
    assert find_repetition_cut("да-да-да. " * 4) is None
    assert find_repetition_cut("да-да-да. " * 20) is not None


def test_guard_triggers_when_chunks_arrive_token_by_token() -> None:
    guard = RepetitionGuard()
    chunk = "Пишу. Приветствие. "
    results = []
    for _ in range(10):
        for index in range(0, len(chunk), 3):
            results.append(guard.feed(chunk[index : index + 3]))
    assert guard.triggered
    assert not all(results)
    assert guard.cleaned_text.strip() == "Пишу. Приветствие."
    # After triggering, later chunks are rejected without growing the clean text.
    assert guard.feed("ещё текст") is False
    assert guard.cleaned_text.strip() == "Пишу. Приветствие."


def test_guard_keeps_one_copy_of_a_long_loop_prefix() -> None:
    guard = RepetitionGuard()
    assert guard.feed("Сначала важное.\n\n")
    assert guard.feed("Пишу. Приветствие. " * 12) is False
    assert guard.cleaned_text == "Сначала важное.\n\nПишу. Приветствие. "
    assert guard.cleaned_text.count("Пишу. Приветствие.") == 1


async def test_persistent_reasoning_loop_returns_degenerate_repetition_error(
    app, client: httpx.AsyncClient, owner: dict
) -> None:
    from sqlalchemy import select

    from app.models.chat import Conversation, Message
    from app.services.chat import PreparedChat, stream_reply

    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    conversation = response.json()

    class AlwaysReasoningLoop:
        name = "test-always-reasoning-loop"

        async def stream(self, messages, model, tools=()):
            for _ in range(50):
                yield ProviderChunk(reasoning="Пишу. Приветствие. ", model=model)

    async with app.state.db.session_factory() as session:
        row = await session.get(Conversation, uuid.UUID(str(conversation["id"])))
        prepared = PreparedChat(
            conversation_id=str(row.id),
            user_message_id="00000000-0000-0000-0000-000000000000",
            model="test-model",
            title="T",
            context=[],
        )
        events = [
            event
            async for event in stream_reply(
                session,
                AlwaysReasoningLoop(),
                row,
                prepared,
                settings=app.state.settings,
            )
        ]

    errors = [event for event in events if event.kind == "error"]
    assert errors and errors[-1].data["code"] == "degenerate_repetition"
    reasoning = "".join(
        str(event.data.get("text") or "") for event in events if event.kind == "reasoning"
    )
    assert reasoning.count("Пишу. Приветствие.") <= 6
    async with app.state.db.session_factory() as session:
        assistant = await session.scalar(
            select(Message)
            .where(Message.conversation_id == uuid.UUID(str(conversation["id"])))
            .where(Message.role == "assistant")
        )
    assert assistant is None
