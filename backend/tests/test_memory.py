from __future__ import annotations

import uuid

from app.models.chat import Message, MessageRole
from app.services.memory import build_context, summarize_if_needed


async def test_long_dialogue_stays_bounded(client, owner, app) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    conversation_id = uuid.UUID(created.json()["id"])

    async with app.state.db.session_factory() as session:
        for index in range(200):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index + 1,
                    role=MessageRole.user if index % 2 == 0 else MessageRole.assistant,
                    content=f"message {index + 1}: " + ("detail " * 100),
                )
            )
        await session.commit()

    await summarize_if_needed(app.state.db, app.state.provider, app.state.settings, conversation_id)

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        context = await build_context(session, conversation, app.state.settings)
        chat_messages = [item for item in context if item.role != "system"]
        assert len(chat_messages) == app.state.settings.memory_recent_messages
        assert sum(len(item.content) for item in context) < 80_000


async def test_rolling_summary_replaces_old_messages(client, owner, app) -> None:
    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    conversation_id = uuid.UUID(created.json()["id"])

    async with app.state.db.session_factory() as session:
        for index in range(10):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index + 1,
                    role=MessageRole.user if index % 2 == 0 else MessageRole.assistant,
                    content=f"message {index + 1}: important detail about the project",
                )
            )
        await session.commit()

    await summarize_if_needed(
        app.state.db,
        app.state.provider,
        app.state.settings,
        conversation_id,
    )

    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary is not None
        assert conversation.summary.startswith("Краткое резюме")
        assert conversation.summary_through_sequence == 6

        context = await build_context(session, conversation, app.state.settings)
        system_messages = [item for item in context if item.role == "system"]
        chat_messages = [item for item in context if item.role != "system"]
        assert len(system_messages) == 2
        assert "Conversation summary so far" in system_messages[1].content
        assert [item.content for item in chat_messages] == [
            f"message {index}: important detail about the project" for index in range(7, 11)
        ]
