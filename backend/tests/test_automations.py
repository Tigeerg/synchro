"""Scheduled prompts / automations (Stage 7)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select

from app.models.agent_execution import AgentQueueItem
from app.models.automation import ScheduledPrompt
from app.models.user import User
from app.services import automations
from app.skills.handlers import HANDLERS, SkillContext
from tests.conftest import register_second_user


def _enable(app) -> None:
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True
    app.state.settings.automation_enabled = True


async def _create_chat(client: httpx.AsyncClient, headers: dict) -> dict:
    response = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_automations_disabled_returns_404(app, client, owner) -> None:
    chat = await _create_chat(client, owner["headers"])
    response = await client.get(
        f"/api/v1/conversations/{chat['id']}/automations", headers=owner["headers"]
    )
    assert response.status_code == 404


async def test_create_list_patch_delete_automation(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    run_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    created = await client.post(
        f"/api/v1/conversations/{chat['id']}/automations",
        json={
            "title": "Утренняя сводка",
            "content": "Сделай сводку дня",
            "run_at": run_at,
            "interval_seconds": 3600,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    prompt_id = created.json()["id"]
    assert created.json()["interval_seconds"] == 3600
    assert created.json()["created_by"] == "user"
    assert created.json()["enabled"] is True

    listed = await client.get(
        f"/api/v1/conversations/{chat['id']}/automations", headers=owner["headers"]
    )
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [prompt_id]

    patched = await client.patch(
        f"/api/v1/automations/{prompt_id}",
        json={"enabled": False, "clear_interval": True},
        headers=owner["headers"],
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["enabled"] is False
    assert patched.json()["interval_seconds"] is None

    deleted = await client.delete(f"/api/v1/automations/{prompt_id}", headers=owner["headers"])
    assert deleted.status_code == 204
    after = await client.get(
        f"/api/v1/conversations/{chat['id']}/automations", headers=owner["headers"]
    )
    assert after.json() == []


async def test_automation_is_owner_scoped(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    created = await client.post(
        f"/api/v1/conversations/{chat['id']}/automations",
        json={
            "title": "Секрет",
            "content": "тайна",
            "run_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    prompt_id = created.json()["id"]

    other = await register_second_user(client)
    assert (
        await client.patch(
            f"/api/v1/automations/{prompt_id}", json={"enabled": False}, headers=other["headers"]
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/automations/{prompt_id}", headers=other["headers"])
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/conversations/{chat['id']}/automations", headers=other["headers"]
        )
    ).status_code == 404


async def test_scheduler_fires_due_once_and_disables(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    created = await client.post(
        f"/api/v1/conversations/{chat['id']}/automations",
        json={
            "title": "One shot",
            "content": "напомни про встречу",
            "run_at": datetime.now(UTC).isoformat(),
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    prompt_id = uuid.UUID(created.json()["id"])

    fired = await automations.run_due_once(app.state.db, app.state.settings, app.state.provider)
    assert fired == 1
    async with app.state.db.session_factory() as session:
        row = await session.get(ScheduledPrompt, prompt_id)
        assert row is not None
        assert row.enabled is False
        assert row.last_run_at is not None
        queued = await session.scalar(
            select(func.count(AgentQueueItem.id)).where(
                AgentQueueItem.conversation_id == uuid.UUID(chat["id"])
            )
        )
        assert queued == 1

    # Already fired and disabled: a second pass does nothing.
    assert await automations.run_due_once(app.state.db, app.state.settings, app.state.provider) == 0


async def test_scheduler_repeats_advances_next_run(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    created = await client.post(
        f"/api/v1/conversations/{chat['id']}/automations",
        json={
            "title": "Repeat",
            "content": "каждый час проверяй",
            "run_at": datetime.now(UTC).isoformat(),
            "interval_seconds": 3600,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    prompt_id = uuid.UUID(created.json()["id"])

    assert await automations.run_due_once(app.state.db, app.state.settings, app.state.provider) == 1
    async with app.state.db.session_factory() as session:
        row = await session.get(ScheduledPrompt, prompt_id)
        assert row is not None
        assert row.enabled is True
        assert row.next_run_at is not None
    # The next run is an hour away, so an immediate second pass fires nothing.
    assert await automations.run_due_once(app.state.db, app.state.settings, app.state.provider) == 0


async def test_reenabling_a_fired_prompt_moves_next_run_forward(app, client, owner) -> None:
    _enable(app)
    chat = await _create_chat(client, owner["headers"])
    created = await client.post(
        f"/api/v1/conversations/{chat['id']}/automations",
        json={
            "title": "Повторно",
            "content": "проверь ещё раз",
            "run_at": datetime.now(UTC).isoformat(),
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    prompt_id = uuid.UUID(created.json()["id"])
    assert await automations.run_due_once(app.state.db, app.state.settings, app.state.provider) == 1

    async with app.state.db.session_factory() as session:
        row = await session.get(ScheduledPrompt, prompt_id)
        assert row is not None and row.enabled is False
        fired_at = row.next_run_at

    # Re-enabling without a new run_at must schedule a fresh instant, otherwise the
    # idempotency key (derived from next_run_at) would collide with the fired item.
    patched = await client.patch(
        f"/api/v1/automations/{prompt_id}", json={"enabled": True}, headers=owner["headers"]
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["enabled"] is True
    async with app.state.db.session_factory() as session:
        row = await session.get(ScheduledPrompt, prompt_id)
        assert row is not None
        assert row.next_run_at != fired_at
        # Make it due again with an instant whose epoch differs from the fired one,
        # so the idempotency key is guaranteed fresh (no same-second collision).
        base = fired_at if fired_at.tzinfo is not None else fired_at.replace(tzinfo=UTC)
        row.next_run_at = base - timedelta(seconds=1)
        await session.commit()
    assert await automations.run_due_once(app.state.db, app.state.settings, app.state.provider) == 1
    async with app.state.db.session_factory() as session:
        queued = await session.scalar(
            select(func.count(AgentQueueItem.id)).where(
                AgentQueueItem.conversation_id == uuid.UUID(chat["id"])
            )
        )
        assert queued == 2


async def test_enabled_requires_the_queue(app) -> None:
    app.state.settings.automation_enabled = True
    app.state.settings.agent_message_queue_enabled = False
    assert automations.enabled(app.state.settings) is False
    app.state.settings.agent_message_queue_enabled = True
    assert automations.enabled(app.state.settings) is True


async def test_schedule_prompt_skill_creates_a_row(app, owner) -> None:
    _enable(app)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        chat = await _create_chat_via_session(session, user)
        context = SkillContext(
            session=session,
            user=user,
            conversation=chat,
            settings=app.state.settings,
        )
        run_at = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
        result = await HANDLERS["schedule_prompt"](
            context,
            {"content": "проверь почту", "run_at": run_at, "title": "Почта", "confirm": True},
        )
        assert result.payload is not None
        assert result.payload["automation"]["title"] == "Почта"
        stored = await session.scalar(
            select(ScheduledPrompt).where(ScheduledPrompt.conversation_id == chat.id)
        )
        assert stored is not None and stored.created_by == "assistant"


async def _create_chat_via_session(session, user: User):
    from app.models.chat import Conversation

    conversation = Conversation(user_id=user.id, title="Chat", model="test-model")
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation
