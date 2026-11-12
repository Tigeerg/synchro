from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest

from app.models.chat import Message, MessageRole
from tests.conftest import register_second_user
from tests.test_conversation_projects import create_chat


async def add_message(
    app,
    conversation_id: str,
    *,
    sequence: int,
    input_tokens: int,
    output_tokens: int,
    cost_rub: str,
) -> None:
    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=uuid.UUID(conversation_id),
                sequence=sequence,
                role=MessageRole.user,
                content="x",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_rub=Decimal(cost_rub),
            )
        )
        await session.commit()


async def test_usage_summary_survives_chat_deletion(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from app.models.user import User

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        user.total_input_tokens = 500
        user.total_output_tokens = 50
        user.total_cost_rub = Decimal("1.25")
        await session.commit()

    chat = await create_chat(client, owner["headers"])
    response = await client.delete(f"/api/v1/conversations/{chat['id']}", headers=owner["headers"])
    assert response.status_code == 204

    usage = (await client.get("/api/v1/usage/summary", headers=owner["headers"])).json()
    assert usage["input_tokens"] == 500
    assert usage["output_tokens"] == 50
    assert usage["cost_rub"] == 1.25


async def test_usage_summary_aggregates_image_usage(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from decimal import Decimal

    from app.models.image_usage import ImageUsage
    from app.models.user import User

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        session.add_all(
            [
                ImageUsage(
                    user_id=user_id,
                    provider="openai_compatible",
                    model="img-a",
                    images=1,
                    cost_rub=Decimal("0.25"),
                ),
                ImageUsage(
                    user_id=user_id,
                    provider="openai_compatible",
                    model="img-b",
                    images=1,
                    cost_rub=Decimal("0.10"),
                ),
            ]
        )
        await session.commit()

    usage = (await client.get("/api/v1/usage/summary", headers=owner["headers"])).json()
    assert usage["image_cost_rub"] == pytest.approx(0.35)
    assert usage["image_count"] == 2


async def test_usage_summary_aggregates_tts_and_stt(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from app.models.stt_usage import STTUsage
    from app.models.tts_usage import TTSUsage

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        session.add_all(
            [
                TTSUsage(
                    user_id=user_id,
                    provider="yandex",
                    voice="alena",
                    characters=100,
                    cost_rub=Decimal("0.1342"),
                ),
                TTSUsage(
                    user_id=user_id,
                    provider="yandex",
                    voice="filipp",
                    characters=50,
                    cost_rub=Decimal("0.0671"),
                ),
                STTUsage(
                    user_id=user_id,
                    provider="yandex",
                    seconds=120,
                    cost_rub=Decimal("0.5"),
                ),
            ]
        )
        await session.commit()

    usage = (await client.get("/api/v1/usage/summary", headers=owner["headers"])).json()
    assert usage["tts_characters"] == 150
    assert usage["tts_cost_rub"] == pytest.approx(0.2013)
    assert usage["stt_seconds"] == 120
    assert usage["stt_cost_rub"] == pytest.approx(0.5)


async def test_conversation_usage_sums_messages_and_summary(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from sqlalchemy import select

    from app.models.chat import Conversation

    chat = await create_chat(client, owner["headers"])
    await add_message(
        app, chat["id"], sequence=1, input_tokens=100, output_tokens=20, cost_rub="0.5"
    )
    await add_message(
        app, chat["id"], sequence=2, input_tokens=300, output_tokens=40, cost_rub="1.25"
    )
    # memory summary usage stored on the conversation
    async with app.state.db.session_factory() as session:
        conv = await session.scalar(
            select(Conversation).where(Conversation.id == uuid.UUID(chat["id"]))
        )
        assert conv is not None
        conv.summary_input_tokens = 10
        conv.summary_output_tokens = 5
        conv.summary_cost_rub = Decimal("0.05")
        await session.commit()

    response = await client.get(
        f"/api/v1/conversations/{chat['id']}/usage", headers=owner["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {
        "input_tokens": 410,  # 100 + 300 + 10
        "output_tokens": 65,  # 20 + 40 + 5
        "cost_rub": 1.8,  # 0.5 + 1.25 + 0.05
        "messages": 2,
        "image_cost_rub": 0.0,
        "image_count": 0,
        "tts_cost_rub": 0.0,
        "tts_characters": 0,
        "stt_cost_rub": 0.0,
        "stt_seconds": 0,
    }


async def test_conversation_usage_empty_chat_returns_zeroes(
    client: httpx.AsyncClient, owner: dict
) -> None:
    chat = await create_chat(client, owner["headers"])

    response = await client.get(
        f"/api/v1/conversations/{chat['id']}/usage", headers=owner["headers"]
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_rub": 0.0,
        "messages": 0,
        "image_cost_rub": 0.0,
        "image_count": 0,
        "tts_cost_rub": 0.0,
        "tts_characters": 0,
        "stt_cost_rub": 0.0,
        "stt_seconds": 0,
    }


async def test_conversation_usage_aggregates_images_for_its_conversation(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    from decimal import Decimal

    from app.models.chat import Conversation
    from app.models.image_usage import ImageUsage
    from app.models.user import User

    user_id = uuid.UUID(owner["user"]["id"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        this = Conversation(user_id=user_id, title="This", model="test-model")
        other = Conversation(user_id=user_id, title="Other", model="test-model")
        session.add_all([this, other])
        await session.commit()
        await session.refresh(this)
        await session.refresh(other)
        # Two images in `this`, one in `other`; must only aggregate `this`.
        session.add_all(
            [
                ImageUsage(
                    user_id=user_id,
                    conversation_id=this.id,
                    provider="openai_compatible",
                    model="img-a",
                    images=1,
                    cost_rub=Decimal("0.25"),
                ),
                ImageUsage(
                    user_id=user_id,
                    conversation_id=this.id,
                    provider="openai_compatible",
                    model="img-b",
                    images=1,
                    cost_rub=Decimal("0.10"),
                ),
                ImageUsage(
                    user_id=user_id,
                    conversation_id=other.id,
                    provider="openai_compatible",
                    model="img-c",
                    images=1,
                    cost_rub=Decimal("9.99"),
                ),
            ]
        )
        await session.commit()

    response = await client.get(f"/api/v1/conversations/{this.id}/usage", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["image_cost_rub"] == pytest.approx(0.35)
    assert body["image_count"] == 2

    other_response = await client.get(
        f"/api/v1/conversations/{other.id}/usage", headers=owner["headers"]
    )
    assert other_response.status_code == 200, other_response.text
    other_body = other_response.json()
    assert other_body["image_cost_rub"] == pytest.approx(9.99)
    assert other_body["image_count"] == 1


async def test_conversation_usage_foreign_chat_returns_404(
    client: httpx.AsyncClient, owner: dict
) -> None:
    second = await register_second_user(client)
    foreign = await create_chat(client, second["headers"])

    response = await client.get(
        f"/api/v1/conversations/{foreign['id']}/usage", headers=owner["headers"]
    )

    assert response.status_code == 404


async def test_conversation_usage_missing_chat_returns_404(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.get(
        "/api/v1/conversations/00000000-0000-0000-0000-000000000000/usage",
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_conversation_usage_unauthenticated_returns_401(
    client: httpx.AsyncClient, owner: dict
) -> None:
    chat = await create_chat(client, owner["headers"])

    response = await client.get(f"/api/v1/conversations/{chat['id']}/usage")

    assert response.status_code == 401


# --- unassigned filter -----------------------------------------------------


async def test_unassigned_returns_only_chats_without_project(
    client: httpx.AsyncClient, owner: dict
) -> None:
    # one chat is assigned to a project, the other stays unassigned
    standalone = await create_chat(client, owner["headers"])
    await create_chat(client, owner["headers"])
    from tests.test_projects import create_project

    project = await create_project(client, owner["headers"])
    assigned = await client.patch(
        f"/api/v1/conversations/{standalone['id']}",
        json={"project_id": project["id"]},
        headers=owner["headers"],
    )
    assert assigned.status_code == 200, assigned.text

    response = await client.get("/api/v1/conversations?unassigned=true", headers=owner["headers"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == len(body["items"])
    assert len(body["items"]) == 1
    assert body["items"][0]["id"] != standalone["id"]
    assert all(item["project_id"] is None for item in body["items"])


async def test_unassigned_with_empty_result_is_empty_list(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.get("/api/v1/conversations?unassigned=true", headers=owner["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 0
    assert body["items"] == []


async def test_unassigned_with_project_id_returns_422(
    client: httpx.AsyncClient, owner: dict
) -> None:
    from tests.test_projects import create_project

    project = await create_project(client, owner["headers"])

    response = await client.get(
        f"/api/v1/conversations?unassigned=true&project_id={project['id']}",
        headers=owner["headers"],
    )

    assert response.status_code == 422
