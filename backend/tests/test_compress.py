from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.chat import (
    CONVERSATION_MODE_FLOW,
    Conversation,
    ConversationBranch,
    Message,
    MessageRole,
)


async def _create_conversation(client, owner) -> uuid.UUID:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


async def _insert_messages(app, conversation_id: uuid.UUID, count: int) -> None:
    async with app.state.db.session_factory() as session:
        for index in range(1, count + 1):
            session.add(
                Message(
                    conversation_id=conversation_id,
                    sequence=index,
                    role=MessageRole.user if index % 2 else MessageRole.assistant,
                    content=f"compress marker {index}",
                )
            )
        await session.commit()


async def test_manual_compress_creates_summary_even_when_early(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    # 5 messages -> cutoff 1 (recent window 4), only one old enough, below the
    # automatic summarize_after threshold (2). Force must still summarize seq 1.
    await _insert_messages(app, conversation_id, 5)

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=owner["headers"]
    )
    assert response.status_code == 200
    body = response.json()
    assert body["summary"] and "резюме" in body["summary"]

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.summary_through_sequence == 1
        assert conversation.summary is not None


async def test_manual_compress_repeated_returns_stable_summary(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _insert_messages(app, conversation_id, 5)

    first = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=owner["headers"]
    )
    assert first.status_code == 200
    summary_1 = first.json()["summary"]

    second = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=owner["headers"]
    )
    assert second.status_code == 200
    # Nothing new to fold in after the first pass, so the summary is stable.
    assert second.json()["summary"] == summary_1


async def test_manual_compress_foreign_chat_returns_404(client, owner, app) -> None:
    from tests.conftest import register_second_user

    conversation_id = await _create_conversation(client, owner)
    other = await register_second_user(client)
    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=other["headers"]
    )
    assert response.status_code == 404


async def test_manual_compress_ignores_branch_messages(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _insert_messages(app, conversation_id, 5)

    async with app.state.db.session_factory() as session:
        first_message = await session.scalar(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.branch_id.is_(None),
            )
            .order_by(Message.sequence.asc())
        )
        assert first_message is not None
        branch = ConversationBranch(
            conversation_id=conversation_id,
            parent_message_id=first_message.id,
            user_id=uuid.UUID(owner["user"]["id"]),
            title="Branch",
        )
        session.add(branch)
        await session.flush()
        session.add(
            Message(
                conversation_id=conversation_id,
                branch_id=branch.id,
                sequence=1,
                role=MessageRole.user,
                content="branch-only content",
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=owner["headers"]
    )
    assert response.status_code == 200

    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        messages = await session.scalars(
            select(Message).where(Message.conversation_id == conversation_id)
        )
        branch_bodies = [m.content for m in messages if m.branch_id is not None]
        assert conversation is not None
        assert conversation.summary is not None
        assert branch_bodies == ["branch-only content"]


async def test_manual_compress_skips_flow_chat(client, owner, app) -> None:
    conversation_id = await _create_conversation(client, owner)
    await _insert_messages(app, conversation_id, 5)
    async with app.state.db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        conversation.mode = CONVERSATION_MODE_FLOW
        await session.commit()

    response = await client.post(
        f"/api/v1/conversations/{conversation_id}/compress", headers=owner["headers"]
    )
    assert response.status_code == 200
    assert response.json()["summary"] is None
