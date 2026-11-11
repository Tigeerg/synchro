from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import select

from app.models.chat import Conversation, ConversationBranch, Message, MessageRole
from tests.conftest import register_second_user
from tests.test_projects import create_project, create_project_conversation


async def add_message(
    app,
    conversation_id: str,
    *,
    sequence: int,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_rub: str = "0",
    branch_id: str | None = None,
) -> None:
    """Insert a message directly into the DB, bypassing the streaming route."""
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
                branch_id=uuid.UUID(branch_id) if branch_id else None,
            )
        )
        await session.commit()


async def add_branch_message(
    app, conversation_id: str, *, input_tokens: int, cost_rub: str
) -> None:
    """Create a branch on the first main-thread message and put one message in it."""
    conv_uuid = uuid.UUID(conversation_id)
    async with app.state.db.session_factory() as session:
        conversation = await session.scalar(
            select(Conversation).where(Conversation.id == conv_uuid)
        )
        assert conversation is not None
        first = await session.scalar(
            select(Message).where(
                Message.conversation_id == conv_uuid,
                Message.branch_id.is_(None),
            )
        )
        assert first is not None
        branch = ConversationBranch(
            conversation_id=conv_uuid,
            parent_message_id=first.id,
            user_id=conversation.user_id,
            title="Branch",
        )
        session.add(branch)
        await session.flush()
        session.add(
            Message(
                conversation_id=conv_uuid,
                branch_id=branch.id,
                sequence=1,
                role=MessageRole.user,
                content="branch-only",
                input_tokens=input_tokens,
                output_tokens=0,
                cost_rub=Decimal(cost_rub),
            )
        )
        await session.commit()


async def test_project_usage_totals_and_by_conversation(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"])
    chat_a = await create_project_conversation(client, owner["headers"], project["id"])
    chat_b = await create_project_conversation(
        client, owner["headers"], project["id"], title="Chat B"
    )

    # another project (owner's too) must stay out of the aggregates
    other_project = await create_project(client, owner["headers"])
    chat_c = await create_project_conversation(client, owner["headers"], other_project["id"])

    await add_message(
        app, chat_a["id"], sequence=1, input_tokens=100, output_tokens=20, cost_rub="0.5"
    )
    await add_message(
        app, chat_a["id"], sequence=2, input_tokens=300, output_tokens=40, cost_rub="1.25"
    )
    await add_message(
        app, chat_b["id"], sequence=1, input_tokens=50, output_tokens=10, cost_rub="0.25"
    )
    await add_message(
        app, chat_c["id"], sequence=1, input_tokens=999, output_tokens=999, cost_rub="9.99"
    )

    response = await client.get(
        f"/api/v1/projects/{project['id']}/usage?days=30", headers=owner["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period"]["days"] == 30
    assert body["totals"] == {
        "messages": 3,
        "input_tokens": 450,
        "output_tokens": 70,
        "cost_rub": 2.0,
    }
    by_conv = {item["conversation_id"]: item for item in body["by_conversation"]}
    assert len(by_conv) == 2
    assert chat_c["id"] not in by_conv

    conv_a = by_conv[chat_a["id"]]
    assert conv_a["messages"] == 2
    assert conv_a["input_tokens"] == 400
    assert conv_a["output_tokens"] == 60
    assert conv_a["cost_rub"] == 1.75

    conv_b = by_conv[chat_b["id"]]
    assert conv_b["messages"] == 1
    assert conv_b["input_tokens"] == 50
    assert conv_b["output_tokens"] == 10
    assert conv_b["cost_rub"] == 0.25


async def test_project_usage_foreign_project_returns_404(
    client: httpx.AsyncClient, owner: dict
) -> None:
    second = await register_second_user(client)
    project = await create_project(client, second["headers"])

    response = await client.get(f"/api/v1/projects/{project['id']}/usage", headers=owner["headers"])

    assert response.status_code == 404


async def test_project_usage_missing_project_returns_404(
    client: httpx.AsyncClient, owner: dict
) -> None:
    response = await client.get(
        "/api/v1/projects/00000000-0000-0000-0000-000000000000/usage",
        headers=owner["headers"],
    )
    assert response.status_code == 404


async def test_project_usage_bad_days_returns_422(client: httpx.AsyncClient, owner: dict) -> None:
    project = await create_project(client, owner["headers"])

    for bad in ("366", "-1"):
        response = await client.get(
            f"/api/v1/projects/{project['id']}/usage?days={bad}", headers=owner["headers"]
        )
        assert response.status_code == 422, bad


async def test_project_usage_empty_project_returns_zeroes(
    client: httpx.AsyncClient, owner: dict
) -> None:
    project = await create_project(client, owner["headers"])

    response = await client.get(
        f"/api/v1/projects/{project['id']}/usage?days=30", headers=owner["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] == {
        "messages": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_rub": 0.0,
    }
    assert body["by_conversation"] == []


async def test_project_usage_ignores_branch_messages(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    project = await create_project(client, owner["headers"])
    chat = await create_project_conversation(client, owner["headers"], project["id"])

    await add_message(
        app, chat["id"], sequence=1, input_tokens=100, output_tokens=20, cost_rub="0.5"
    )
    await add_branch_message(app, chat["id"], input_tokens=700, cost_rub="7.0")

    response = await client.get(
        f"/api/v1/projects/{project['id']}/usage?days=30", headers=owner["headers"]
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"] == {
        "messages": 1,
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_rub": 0.5,
    }


async def test_project_usage_days_zero_includes_old_messages(
    client: httpx.AsyncClient, owner: dict, app
) -> None:
    """days=0 (the "all time" sentinel) spans everything recorded for the
    project, including messages older than the default 30-day window."""
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    project = await create_project(client, owner["headers"])
    chat = await create_project_conversation(client, owner["headers"], project["id"])
    chat_uuid = uuid.UUID(chat["id"])
    now = datetime.now(UTC)

    async with app.state.db.session_factory() as session:
        session.add(
            Message(
                conversation_id=chat_uuid,
                sequence=1,
                role=MessageRole.user,
                content="x",
                input_tokens=100,
                output_tokens=20,
                cost_rub=Decimal("0.5"),
                created_at=now - timedelta(days=90),
            )
        )
        await session.commit()

    # 30-day window excludes the old message
    response = await client.get(
        f"/api/v1/projects/{project['id']}/usage?days=30", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["totals"]["messages"] == 0

    # "all time" (days=0) includes it
    response = await client.get(
        f"/api/v1/projects/{project['id']}/usage?days=0", headers=owner["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period"]["days"] == 0
    assert body["totals"] == {
        "messages": 1,
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_rub": 0.5,
    }
