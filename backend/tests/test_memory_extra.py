from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from app.services.ai.base import (
    ProviderChunk,
    ProviderError,
    ProviderMessage,
    ProviderResult,
)
from app.services.memory import summarize_if_needed


class CapturingProvider:
    name = "capturing"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def stream(
        self, messages: list[ProviderMessage], model: str
    ) -> AsyncIterator[ProviderChunk]:
        yield ProviderChunk()

    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        prompt = messages[-1].content
        self.prompts.append(prompt)
        return ProviderResult(
            text=f"summary {len(self.prompts)}",
            input_tokens=100,
            output_tokens=50,
            cost_rub=0.01,
            model=model,
            finish_reason="stop",
        )


class EmptyProvider(CapturingProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.prompts.append(messages[-1].content)
        return ProviderResult(
            text="   ",
            input_tokens=100,
            output_tokens=0,
            cost_rub=0.01,
            model=model,
            finish_reason="stop",
        )


class TruncatedProvider(CapturingProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.prompts.append(messages[-1].content)
        return ProviderResult(
            text="partial summary",
            input_tokens=100,
            output_tokens=20,
            cost_rub=0.01,
            model=model,
            finish_reason="length",
        )


class ContentFilteredProvider(TruncatedProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.prompts.append(messages[-1].content)
        return ProviderResult(
            text="filtered summary",
            input_tokens=100,
            output_tokens=20,
            cost_rub=0.01,
            model=model,
            finish_reason="content_filter",
        )


class NoFinishProvider(TruncatedProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.prompts.append(messages[-1].content)
        return ProviderResult(
            text="unknown summary",
            input_tokens=100,
            output_tokens=20,
            cost_rub=0.01,
            model=model,
            finish_reason=None,
        )


class FailSecondProvider(CapturingProvider):
    async def complete(self, messages: list[ProviderMessage], model: str) -> ProviderResult:
        self.prompts.append(messages[-1].content)
        if len(self.prompts) > 1:
            raise ProviderError("second chunk failed")
        return ProviderResult(
            text="first chunk summary",
            input_tokens=100,
            output_tokens=50,
            cost_rub=0.01,
            model=model,
            finish_reason="stop",
        )


async def _create_conversation(client, owner) -> uuid.UUID:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    return uuid.UUID(response.json()["id"])


async def test_summary_includes_every_message_and_records_usage(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        from app.models.chat import Message, MessageRole

        for index in range(1, 121):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user if index % 2 else MessageRole.assistant,
                    content=f"MARKER_{index} " + ("x" * 800),
                )
            )
        await session.commit()

    provider = CapturingProvider()
    await summarize_if_needed(app.state.db, provider, app.state.settings, conversation_id)

    assert len(provider.prompts) > 1
    combined = "\n".join(provider.prompts)
    for index in range(1, 117):
        assert f"MARKER_{index}" in combined

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary_through_sequence == 116
        assert conversation.summary == f"summary {len(provider.prompts)}"
        assert conversation.summary_input_tokens == 100 * len(provider.prompts)
        assert conversation.summary_output_tokens == 50 * len(provider.prompts)
        assert float(conversation.summary_cost_rub) == 0.01 * len(provider.prompts)

    usage = await client.get("/api/v1/usage/summary", headers=owner["headers"])
    assert usage.json()["input_tokens"] == 100 * len(provider.prompts)


async def test_truncated_summary_does_not_move_cutoff(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        from app.models.chat import Message, MessageRole

        for index in range(1, 11):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user,
                    content=f"message {index}",
                )
            )
        await session.commit()

    provider = TruncatedProvider()
    await summarize_if_needed(app.state.db, provider, app.state.settings, conversation_id)

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary is None
        assert conversation.summary_through_sequence == 0
        assert conversation.summary_input_tokens == 100


async def test_filtered_and_unknown_finish_reason_do_not_move_cutoff(client, owner, app) -> None:
    for provider in (ContentFilteredProvider(), NoFinishProvider()):
        conversation_id = await _create_conversation(client, owner)
        async with app.state.db.session_factory() as session:
            from app.models.chat import Message, MessageRole

            for index in range(1, 11):
                session.add(
                    Message(
                        conversation_id=conversation_id,
                        sequence=index,
                        role=MessageRole.user,
                        content=f"message {index}",
                    )
                )
            await session.commit()
        await summarize_if_needed(app.state.db, provider, app.state.settings, conversation_id)
        async with app.state.db.session_factory() as session:
            from app.models.chat import Conversation

            conversation = await session.get(Conversation, conversation_id)
            assert conversation is not None
            assert conversation.summary_through_sequence == 0


async def test_partial_run_records_spent_tokens(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        from app.models.chat import Message, MessageRole

        for index in range(1, 121):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user,
                    content=f"MARKER_{index} " + ("x" * 800),
                )
            )
        await session.commit()

    provider = FailSecondProvider()
    await summarize_if_needed(app.state.db, provider, app.state.settings, conversation_id)

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary is None
        assert conversation.summary_through_sequence == 0
        assert conversation.summary_input_tokens == 100
        assert conversation.summary_output_tokens == 50
        assert float(conversation.summary_cost_rub) == 0.01


async def test_empty_summary_does_not_move_cutoff(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    async with app.state.db.session_factory() as session:
        from app.models.chat import Message, MessageRole

        for index in range(1, 11):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user,
                    content=f"message {index}",
                )
            )
        await session.commit()

    provider = EmptyProvider()
    await summarize_if_needed(app.state.db, provider, app.state.settings, conversation_id)

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary is None
        assert conversation.summary_through_sequence == 0
