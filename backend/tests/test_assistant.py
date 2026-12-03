"""Step 4.5.1 / Э0: tasks, goals, events, notes CRUD and today's agenda."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx

from tests.conftest import register_second_user


def _auth(owner: dict) -> dict:
    return owner["headers"]


async def _create_task(client: httpx.AsyncClient, headers: dict, **payload) -> dict:
    body = {"title": "Купить хлеб", **payload}
    response = await client.post("/api/v1/tasks", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_task_crud(client: httpx.AsyncClient, owner: dict) -> None:
    task = await _create_task(
        client, _auth(owner), description="два батона", priority="high", due_window="week"
    )
    assert task["status"] == "open"
    assert task["priority"] == "high"
    assert task["due_window"] == "week"

    listing = await client.get("/api/v1/tasks", headers=_auth(owner))
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    patched = await client.patch(
        f"/api/v1/tasks/{task['id']}", json={"title": "Купить молоко"}, headers=_auth(owner)
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Купить молоко"

    completed = await client.post(f"/api/v1/tasks/{task['id']}/complete", headers=_auth(owner))
    assert completed.status_code == 200
    assert completed.json()["status"] == "done"
    assert completed.json()["completed_at"] is not None

    deleted = await client.delete(f"/api/v1/tasks/{task['id']}", headers=_auth(owner))
    assert deleted.status_code == 204
    missing = await client.get(f"/api/v1/tasks/{task['id']}", headers=_auth(owner))
    assert missing.status_code == 404


async def test_task_needs_info_status(client: httpx.AsyncClient, owner: dict) -> None:
    """The tracker's fourth column ("needs info") is a valid status."""
    task = await _create_task(client, _auth(owner))
    patched = await client.patch(
        f"/api/v1/tasks/{task['id']}", json={"status": "needs_info"}, headers=_auth(owner)
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "needs_info"

    listing = await client.get("/api/v1/tasks", headers=_auth(owner))
    statuses = {item["status"] for item in listing.json()["items"]}
    assert "needs_info" in statuses


def test_parse_quick_add() -> None:
    from datetime import UTC, datetime, timedelta

    from app.services.quick_add import parse_quick_add

    now = datetime(2026, 11, 18, 8, 0, tzinfo=UTC)
    parsed = parse_quick_add("#работа !p1 @Клиенты Позвонить завтра в 15:00", now=now)
    assert parsed.title == "Позвонить"
    assert parsed.labels == ["работа"]
    assert parsed.priority == "high"
    assert parsed.list_name == "Клиенты"
    assert parsed.due_at == datetime(2026, 11, 19, 15, 0, tzinfo=UTC)
    assert parsed.due_at - now < timedelta(days=2)


async def test_quick_add_and_subtasks(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/tasks/quick-add",
        json={"text": "#дом Купить хлеб завтра"},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["title"] == "Купить хлеб"
    assert task["labels"] == ["дом"]
    assert task["due_at"] is not None

    filtered = await client.get("/api/v1/tasks", params={"label": "дом"}, headers=owner["headers"])
    assert any(item["id"] == task["id"] for item in filtered.json()["items"])

    subtask = await client.post(
        f"/api/v1/tasks/{task['id']}/subtasks",
        json={"title": "Взять сдачу"},
        headers=owner["headers"],
    )
    assert subtask.status_code == 201
    assert subtask.json()["parent_id"] == task["id"]

    inbox = await client.get("/api/v1/tasks/inbox", headers=owner["headers"])
    assert inbox.status_code == 200
    today = await client.get("/api/v1/tasks/today", headers=owner["headers"])
    assert today.status_code == 200


async def test_notes_keep_fields_and_trash(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/notes",
        json={
            "title": "Список",
            "kind": "checklist",
            "color": "yellow",
            "checklist": [{"id": "1", "text": "молоко", "done": False}],
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["kind"] == "checklist"
    assert note["color"] == "yellow"
    assert note["pinned"] is False

    pinned = await client.patch(
        f"/api/v1/notes/{note['id']}",
        json={"pinned": True, "checklist": [{"id": "1", "text": "молоко", "done": True}]},
        headers=owner["headers"],
    )
    assert pinned.json()["pinned"] is True

    archived = await client.patch(
        f"/api/v1/notes/{note['id']}", json={"archived": True}, headers=owner["headers"]
    )
    assert archived.json()["archived"] is True
    active = await client.get("/api/v1/notes", headers=owner["headers"])
    assert all(item["id"] != note["id"] for item in active.json()["items"])
    archived_list = await client.get(
        "/api/v1/notes", params={"archived": "true"}, headers=owner["headers"]
    )
    assert any(item["id"] == note["id"] for item in archived_list.json()["items"])

    await client.delete(f"/api/v1/notes/{note['id']}", headers=owner["headers"])
    trashed = await client.get(
        "/api/v1/notes", params={"trashed": "true"}, headers=owner["headers"]
    )
    assert any(item["id"] == note["id"] for item in trashed.json()["items"])
    restored = await client.post(f"/api/v1/notes/{note['id']}/restore", headers=owner["headers"])
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None


async def test_task_search_and_filters(client: httpx.AsyncClient, owner: dict) -> None:
    await _create_task(client, _auth(owner), title="Позвонить маме", category="дом")
    await _create_task(client, _auth(owner), title="Отчёт за квартал", category="работа")

    by_text = await client.get("/api/v1/tasks?q=маме", headers=_auth(owner))
    assert [item["title"] for item in by_text.json()["items"]] == ["Позвонить маме"]

    by_category = await client.get("/api/v1/tasks?category=работа", headers=_auth(owner))
    assert [item["title"] for item in by_category.json()["items"]] == ["Отчёт за квартал"]


async def test_foreign_records_are_404(client: httpx.AsyncClient, owner: dict) -> None:
    task = await _create_task(client, _auth(owner))
    other = await register_second_user(client)
    response = await client.get(f"/api/v1/tasks/{task['id']}", headers=other["headers"])
    assert response.status_code == 404
    patch = await client.patch(
        f"/api/v1/tasks/{task['id']}", json={"title": "x"}, headers=other["headers"]
    )
    assert patch.status_code == 404


async def test_goal_crud_and_task_link(client: httpx.AsyncClient, owner: dict) -> None:
    goal_response = await client.post(
        "/api/v1/goals",
        json={"title": "Выучить английский", "horizon": "quarter"},
        headers=_auth(owner),
    )
    assert goal_response.status_code == 201
    goal = goal_response.json()
    assert goal["status"] == "active"

    task = await _create_task(client, _auth(owner), goal_id=goal["id"])
    assert task["goal_id"] == goal["id"]

    listing = await client.get("/api/v1/goals?horizon=quarter", headers=_auth(owner))
    assert len(listing.json()["items"]) == 1

    deleted = await client.delete(f"/api/v1/goals/{goal['id']}", headers=_auth(owner))
    assert deleted.status_code == 204


async def test_event_crud_and_range(client: httpx.AsyncClient, owner: dict) -> None:
    now = datetime.now(UTC)
    started = (now + timedelta(hours=2)).replace(microsecond=0)
    response = await client.post(
        "/api/v1/events",
        json={"title": "Встреча", "starts_at": started.isoformat(), "location": "Офис"},
        headers=_auth(owner),
    )
    assert response.status_code == 201, response.text
    event = response.json()

    in_range = await client.get(
        "/api/v1/events",
        params={
            "from": (now - timedelta(days=1)).isoformat(),
            "to": (now + timedelta(days=1)).isoformat(),
        },
        headers=_auth(owner),
    )
    assert [item["id"] for item in in_range.json()["items"]] == [event["id"]]

    patched = await client.patch(
        f"/api/v1/events/{event['id']}", json={"title": "Встреча 2"}, headers=_auth(owner)
    )
    assert patched.json()["title"] == "Встреча 2"

    assert (
        await client.delete(f"/api/v1/events/{event['id']}", headers=_auth(owner))
    ).status_code == 204


async def test_notes_crud_and_search(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/notes",
        json={"title": "Идея", "body": "Сделать приложение", "tags": ["идеи"]},
        headers=_auth(owner),
    )
    assert created.status_code == 201
    note = created.json()
    assert note["tags"] == ["идеи"]

    by_text = await client.get("/api/v1/notes?q=приложение", headers=_auth(owner))
    assert len(by_text.json()["items"]) == 1

    by_tag = await client.get("/api/v1/notes?tag=идеи", headers=_auth(owner))
    assert len(by_tag.json()["items"]) == 1

    patched = await client.patch(
        f"/api/v1/notes/{note['id']}", json={"body": "Сделать приложение 2"}, headers=_auth(owner)
    )
    assert patched.json()["body"] == "Сделать приложение 2"

    assert (
        await client.delete(f"/api/v1/notes/{note['id']}", headers=_auth(owner))
    ).status_code == 204


async def test_agenda_today(client: httpx.AsyncClient, owner: dict) -> None:
    now = datetime.now(UTC)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    await _create_task(client, _auth(owner), title="Дело на сегодня", due_at=day_start.isoformat())
    await _create_task(
        client,
        _auth(owner),
        title="Просроченное",
        due_at=(day_start - timedelta(days=1)).isoformat(),
    )
    await _create_task(client, _auth(owner), title="Без срока")
    await client.post(
        "/api/v1/events",
        json={
            "title": "Созвон",
            # Always inside today: "now + 1h" rolls into tomorrow near the end of
            # the UTC day and the agenda then legitimately excludes it.
            "starts_at": (day_start + timedelta(hours=12)).isoformat(),
        },
        headers=_auth(owner),
    )

    agenda = await client.get("/api/v1/agenda/today", headers=_auth(owner))
    assert agenda.status_code == 200
    body = agenda.json()
    assert [item["title"] for item in body["tasks_today"]] == ["Дело на сегодня"]
    assert [item["title"] for item in body["tasks_overdue"]] == ["Просроченное"]
    assert [item["title"] for item in body["events_today"]] == ["Созвон"]


async def test_task_rejects_unknown_goal(client: httpx.AsyncClient, owner: dict) -> None:
    response = await client.post(
        "/api/v1/tasks",
        json={"title": "x", "goal_id": str(uuid.uuid4())},
        headers=_auth(owner),
    )
    assert response.status_code == 404


async def test_skill_handler_creates_task_and_digest(app, owner: dict) -> None:
    """The secretary's `create_task` skill writes a real row; digest reads it back."""
    from sqlalchemy import select

    from app.models.task import Task
    from app.models.user import User
    from app.skills.handlers import HANDLERS, SkillContext

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        context = SkillContext(session=session, user=user, conversation=None)  # type: ignore[arg-type]

        created = await HANDLERS["create_task"](context, {"title": "Позвонить в банк"})
        assert "Создано дело" in created.summary
        assert created.payload["task"]["title"] == "Позвонить в банк"

        listed = await HANDLERS["list_tasks"](context, {"q": "банк"})
        assert listed.payload["total"] == 1

        digest = await HANDLERS["daily_digest"](context, {})
        assert "Сегодня" in digest.summary
        # Step 4.5 Э4: the digest includes unread news alongside tasks/events.
        assert "news" in digest.payload

        rows = (await session.scalars(select(Task))).all()
        assert [row.title for row in rows] == ["Позвонить в банк"]


async def test_skill_update_plan(app, client: httpx.AsyncClient, owner: dict) -> None:
    """update_plan stores the Focus Chain plan on the conversation."""
    from app.models.chat import Conversation
    from app.models.user import User
    from app.skills.handlers import HANDLERS, SkillContext

    created = await client.post(
        "/api/v1/conversations", json={"model": "test-model"}, headers=owner["headers"]
    )
    assert created.status_code == 201
    conversation_id = uuid.UUID(created.json()["id"])

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        conversation = await session.get(Conversation, conversation_id)
        assert user is not None and conversation is not None
        context = SkillContext(session=session, user=user, conversation=conversation)
        result = await HANDLERS["update_plan"](
            context,
            {
                "steps": [
                    {"text": "Собрать данные", "status": "done"},
                    {"text": "Построить график", "status": "in_progress"},
                    {"text": "Свести таблицу"},
                ]
            },
        )
        assert "План обновлён" in result.summary
        await session.refresh(conversation)
        assert conversation.plan == [
            {"text": "Собрать данные", "status": "done"},
            {"text": "Построить график", "status": "in_progress"},
            {"text": "Свести таблицу", "status": "pending"},
        ]


async def test_skill_handlers_task_lists(app, owner: dict) -> None:
    """create_task_list/list_task_lists and create_task with list_id/kind work."""
    from app.models.user import User
    from app.skills.handlers import HANDLERS, SkillContext

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        context = SkillContext(session=session, user=user, conversation=None)  # type: ignore[arg-type]

        created = await HANDLERS["create_task_list"](context, {"title": "Дела на неделю"})
        assert "Создан список" in created.summary
        list_id = created.payload["list"]["id"]

        listed = await HANDLERS["list_task_lists"](context, {})
        assert listed.payload["items"][0]["title"] == "Дела на неделю"

        item = await HANDLERS["create_task"](
            context, {"title": "Позвонить", "list_id": list_id, "kind": "item"}
        )
        assert "Создано дело" in item.summary
        heading = await HANDLERS["create_task"](
            context, {"title": "--- Понедельник ---", "list_id": list_id, "kind": "heading"}
        )
        assert "Создано дело" in heading.summary


async def test_task_lists_with_headings_and_items(client: httpx.AsyncClient, owner: dict) -> None:
    created = await client.post(
        "/api/v1/task-lists",
        json={"title": "Дела на неделю", "description": "План"},
        headers=_auth(owner),
    )
    assert created.status_code == 201, created.text
    list_id = created.json()["id"]

    heading = await client.post(
        "/api/v1/tasks",
        json={"title": "--- Понедельник ---", "kind": "heading", "list_id": list_id},
        headers=_auth(owner),
    )
    assert heading.status_code == 201, heading.text
    assert heading.json()["kind"] == "heading"
    assert heading.json()["position"] == 1

    item = await client.post(
        "/api/v1/tasks",
        json={"title": "Позвонить в банк", "kind": "item", "list_id": list_id},
        headers=_auth(owner),
    )
    assert item.json()["position"] == 2

    in_list = await client.get(f"/api/v1/tasks?list_id={list_id}", headers=_auth(owner))
    assert [row["title"] for row in in_list.json()["items"]] == [
        "--- Понедельник ---",
        "Позвонить в банк",
    ]

    # A flat task view (agenda/upcoming) hides list headings.
    flat = await client.get("/api/v1/tasks", headers=_auth(owner))
    assert [row["title"] for row in flat.json()["items"]] == ["Позвонить в банк"]

    other = await register_second_user(client)
    assert (
        await client.get(f"/api/v1/task-lists/{list_id}", headers=other["headers"])
    ).status_code == 404

    deleted = await client.delete(f"/api/v1/task-lists/{list_id}", headers=_auth(owner))
    assert deleted.status_code == 204
    after = await client.get("/api/v1/tasks", headers=_auth(owner))
    assert after.json()["total"] == 0
