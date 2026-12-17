"""Project workspace: work items, overview, materials, team, inbox (A2)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.models.project import Project
from app.models.project_work_item import ProjectMember, ProjectWorkItem
from app.models.user import User
from app.services import agent_queue
from app.services.workspace import create_file
from tests.conftest import register_second_user


class _Stream:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self.offset >= len(self.data):
            return b""
        if size is None or size < 0:
            size = len(self.data)
        chunk = self.data[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk


def _enable(app) -> None:
    app.state.settings.project_workspace_enabled = True


async def _project(app, owner, *, goal: str | None = None) -> uuid.UUID:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(
            user_id=user.id,
            name="Документация",
            goal=goal,
            agent_keys=["curator", "documentalist", "reviewer"],
            default_agent_key="curator",
            agent_models={},
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)
        return project.id


async def test_workspace_off_hides_endpoints(app, client, owner) -> None:
    project_id = await _project(app, owner)
    config = await client.get(f"/api/v1/projects/{project_id}/workspace", headers=owner["headers"])
    assert config.status_code == 200
    assert config.json() == {"enabled": False}
    listed = await client.get(f"/api/v1/projects/{project_id}/work-items", headers=owner["headers"])
    assert listed.status_code == 404


async def test_work_item_lifecycle_and_accept(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={
            "title": "Переработать §3",
            "goal": "единый стиль",
            "expected_result": "§3 + схема",
            "assignee_kind": "agent",
            "assignee_ref": "documentalist",
            "reviewer_kind": "agent",
            "reviewer_ref": "reviewer",
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    assert created.json()["status"] == "proposed"

    # Invalid jump is rejected.
    bad = await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"status": "accepted"},
        headers=owner["headers"],
    )
    assert bad.status_code == 422

    for status in ("ready", "in_progress", "review"):
        step = await client.patch(
            f"/api/v1/projects/{project_id}/work-items/{item_id}",
            json={"status": status},
            headers=owner["headers"],
        )
        assert step.status_code == 200, step.text
        assert step.json()["status"] == status

    # Request changes preserves the note in history.
    changes = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/request-changes",
        json={"notes": "добавить оглавление"},
        headers=owner["headers"],
    )
    assert changes.status_code == 200, changes.text
    assert changes.json()["status"] == "ready"

    await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"status": "in_progress"},
        headers=owner["headers"],
    )
    await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"status": "review"},
        headers=owner["headers"],
    )
    accepted = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/accept",
        headers=owner["headers"],
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    detail = await client.get(
        f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=owner["headers"]
    )
    kinds = [event["kind"] for event in detail.json()["events"]]
    assert "changes_requested" in kinds and "accepted" in kinds


async def test_overview_is_computed(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner, goal="одно руководство")
    first = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={"title": "Инвентаризация", "status": "accepted"},
        headers=owner["headers"],
    )
    await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={"title": "Структура", "status": "proposed"},
        headers=owner["headers"],
    )
    assert first.status_code == 201
    overview = await client.get(
        f"/api/v1/projects/{project_id}/workspace/overview", headers=owner["headers"]
    )
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["goal"] == "одно руководство"
    assert body["total"] == 2
    assert [i["title"] for i in body["needs_decision"]] == ["Структура"]


async def test_team_lists_roles_and_owner(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    team = await client.get(f"/api/v1/projects/{project_id}/team", headers=owner["headers"])
    assert team.status_code == 200, team.text
    body = team.json()
    refs = {m["ref"] for m in body["members"]}
    assert {"curator", "documentalist", "reviewer"} <= refs
    assert body["human_invites_available"] is False
    assert any(m["kind"] == "human" for m in body["members"])


async def test_priority_roundtrip(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    base = f"/api/v1/projects/{project_id}/work-items"
    created = await client.post(base, json={"title": "Priority"}, headers=owner["headers"])
    assert created.json()["priority"] == "normal"
    item_url = f"{base}/{created.json()['id']}"
    updated = await client.patch(item_url, json={"priority": "urgent"}, headers=owner["headers"])
    assert updated.json()["priority"] == "urgent"
    assert (await client.get(item_url, headers=owner["headers"])).json()["priority"] == "urgent"
    invalid = await client.patch(item_url, json={"priority": "critical"}, headers=owner["headers"])
    assert invalid.status_code == 422


async def test_dependencies_reject_foreign_self_and_cycles(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    other_project = await _project(app, owner)
    base = f"/api/v1/projects/{project_id}/work-items"
    foreign = await _ready_item(client, owner, other_project)
    bad = await client.post(
        base, json={"title": "Foreign", "dependencies": [foreign]}, headers=owner["headers"]
    )
    assert bad.status_code == 422
    first = await _ready_item(client, owner, project_id)
    second = await _ready_item(client, owner, project_id, dependencies=[first])
    for deps in ([first], [second], [str(uuid.uuid4())], [foreign]):
        response = await client.patch(
            f"{base}/{first}", json={"dependencies": deps}, headers=owner["headers"]
        )
        assert response.status_code == 422
    # Branches may share the same prerequisite.
    await _ready_item(client, owner, project_id, dependencies=[first])


async def test_run_requires_accepted_dependencies(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    first = await _ready_item(client, owner, project_id)
    second = await _ready_item(client, owner, project_id, dependencies=[first])
    url = f"/api/v1/projects/{project_id}/work-items"
    response = await client.post(f"{url}/{second}/run", headers=owner["headers"])
    assert response.status_code == 422
    await client.post(f"{url}/{first}/accept", headers=owner["headers"])
    assert (await client.post(f"{url}/{second}/run", headers=owner["headers"])).status_code == 202


async def test_cannot_delete_referenced_prerequisite(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    first = await _ready_item(client, owner, project_id)
    second = await _ready_item(client, owner, project_id, dependencies=[first])
    base = f"/api/v1/projects/{project_id}/work-items"
    accepted = await client.post(f"{base}/{first}/accept", headers=owner["headers"])
    assert accepted.status_code == 200

    deleted = await client.delete(f"{base}/{first}", headers=owner["headers"])
    assert deleted.status_code == 422
    assert "dependencies" in deleted.text
    prerequisite = await client.get(f"{base}/{first}", headers=owner["headers"])
    assert prerequisite.status_code == 200
    assert prerequisite.json()["status"] == "accepted"
    dependent = await client.get(f"{base}/{second}", headers=owner["headers"])
    assert dependent.json()["dependencies"] == [first]
    started = await client.post(f"{base}/{second}/run", headers=owner["headers"])
    assert started.status_code == 202, started.text


async def test_team_configuration_is_persisted_and_validated(app, client, owner) -> None:
    from app.catalog.loader import get_agent

    _enable(app)
    project_id = await _project(app, owner)
    base = f"/api/v1/projects/{project_id}"
    original = (await client.get(f"{base}/team", headers=owner["headers"])).json()["members"]
    assert all(m["hands_off_to"] is None for m in original)
    role = get_agent("documentalist")
    assert role is not None
    payload = {
        "project_title": "Technical writer",
        "responsibility": "Prepare the manual",
        "reports_to": "curator",
        "hands_off_to": "reviewer",
        "project_skills": list(role.skills[:1]),
    }
    url = f"{base}/workspace/team/documentalist"
    configured = await client.put(url, json=payload, headers=owner["headers"])
    assert configured.status_code == 200, configured.text
    assert configured.json()["name"] != "Technical writer"
    again = (await client.get(f"{base}/team", headers=owner["headers"])).json()["members"]
    card = next(m for m in again if m["ref"] == "documentalist")
    assert all(card[key] == value for key, value in payload.items())
    cycle = await client.put(
        f"{base}/workspace/team/curator",
        json={"reports_to": "documentalist"},
        headers=owner["headers"],
    )
    assert cycle.status_code == 422
    for invalid in (
        {"reports_to": "missing"},
        {"reports_to": "documentalist"},
        {"project_skills": ["nonexistent"]},
    ):
        assert (await client.put(url, json=invalid, headers=owner["headers"])).status_code == 422
    other = await register_second_user(client)
    assert (await client.put(url, json={}, headers=other["headers"])).status_code == 404
    assert (
        await client.put(f"{base}/workspace/team/unknown", json={}, headers=owner["headers"])
    ).status_code == 404
    cleared = await client.put(
        url, json={"reports_to": "owner", "project_title": None}, headers=owner["headers"]
    )
    assert cleared.json()["reports_to"] == "owner"
    assert cleared.json()["project_title"] is None


async def test_team_relations_come_from_assignments_not_role_order(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    await _ready_item(
        client,
        owner,
        project_id,
        assignee_ref="documentalist",
        reviewer_ref="curator",
    )
    cards = (
        await client.get(f"/api/v1/projects/{project_id}/team", headers=owner["headers"])
    ).json()["members"]
    by_ref = {card["ref"]: card for card in cards}
    assert by_ref["documentalist"]["hands_off_to"] == "curator"
    assert by_ref["curator"]["reviews"] == "documentalist"
    assert by_ref["reviewer"]["hands_off_to"] is None
    assert "Переработать" in by_ref["documentalist"]["responsibility"]
    # A different project does not inherit this configuration or these relations.
    other_project = await _project(app, owner)
    other_cards = (
        await client.get(f"/api/v1/projects/{other_project}/team", headers=owner["headers"])
    ).json()["members"]
    assert all(card["hands_off_to"] is None for card in other_cards)


async def test_overview_groups_do_not_overlap(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    first = await _ready_item(client, owner, project_id)
    await _ready_item(client, owner, project_id, dependencies=[first])
    await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{first}",
        json={"status": "in_progress", "hold": "waiting_user"},
        headers=owner["headers"],
    )
    response = await client.get(
        f"/api/v1/projects/{project_id}/workspace/overview", headers=owner["headers"]
    )
    body = response.json()
    ids = [item["id"] for key in ("now", "next", "blocked", "needs_decision") for item in body[key]]
    assert len(ids) == len(set(ids)) == 2
    assert len(body["blocked"]) == len(body["needs_decision"]) == 1


async def test_materials_grouping_and_context(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        src = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"old\n"),
            "§3.md",
            "text/markdown",
            None,
        )
        result = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"new\n"),
            "§3-new.md",
            "text/markdown",
            None,
        )
        result.material_kind = "result"
        await session.commit()
        src_id, result_id = src.id, result.id

    grouped = await client.get(f"/api/v1/projects/{project_id}/materials", headers=owner["headers"])
    assert grouped.status_code == 200, grouped.text
    body = grouped.json()
    assert any(m["name"] == "§3.md" for m in body["source"])
    assert any(m["name"] == "§3-new.md" for m in body["result"])

    # Link the result as output and the source as input of one item.
    item = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={
            "title": "§3",
            "materials": [
                {"file_id": str(src_id), "role": "source"},
                {"file_id": str(result_id), "role": "output"},
            ],
        },
        headers=owner["headers"],
    )
    assert item.status_code == 201, item.text

    context = await client.get(
        f"/api/v1/projects/{project_id}/materials/{result_id}/context",
        headers=owner["headers"],
    )
    assert context.status_code == 200, context.text
    assert "§3.md" in context.json()["replaces"]


async def test_inbox_suggestion_does_not_change_plan_until_accepted(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    before = await client.get(f"/api/v1/projects/{project_id}/work-items", headers=owner["headers"])
    assert before.json() == []

    suggestion = await client.post(
        f"/api/v1/projects/{project_id}/inbox",
        json={"kind": "task", "content": "Добавить раздел про безопасность"},
        headers=owner["headers"],
    )
    assert suggestion.status_code == 201, suggestion.text
    suggestion_id = suggestion.json()["id"]

    still = await client.get(f"/api/v1/projects/{project_id}/work-items", headers=owner["headers"])
    assert still.json() == []

    accepted = await client.post(
        f"/api/v1/projects/{project_id}/inbox/{suggestion_id}/accept",
        json={"create_item": True},
        headers=owner["headers"],
    )
    assert accepted.status_code == 200, accepted.text
    after = await client.get(f"/api/v1/projects/{project_id}/work-items", headers=owner["headers"])
    assert [i["title"] for i in after.json()] == ["Добавить раздел про безопасность"]


async def test_work_items_are_owner_scoped(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    other = await register_second_user(client)
    response = await client.get(
        f"/api/v1/projects/{project_id}/work-items", headers=other["headers"]
    )
    assert response.status_code == 404


async def test_work_item_survives_reload(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={"title": "Переживает перезагрузку"},
        headers=owner["headers"],
    )
    assert created.status_code == 201
    again = await client.get(f"/api/v1/projects/{project_id}/work-items", headers=owner["headers"])
    assert [i["title"] for i in again.json()] == ["Переживает перезагрузку"]
    async with app.state.db.session_factory() as session:
        stored = await session.scalar(
            select(ProjectWorkItem).where(ProjectWorkItem.project_id == project_id)
        )
        assert stored is not None


def _enable_run(app) -> None:
    _enable(app)
    app.state.settings.agent_journal_enabled = True
    app.state.settings.agent_message_queue_enabled = True


async def _ready_item(client, owner, project_id, **extra) -> str:
    payload = {
        "title": "Переработать §3",
        "goal": "единый стиль",
        "expected_result": "§3 + схема",
        "assignee_kind": "agent",
        "assignee_ref": "curator",
        "reviewer_kind": "agent",
        "reviewer_ref": "reviewer",
        **extra,
    }
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items", json=payload, headers=owner["headers"]
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    ready = await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"status": "ready"},
        headers=owner["headers"],
    )
    assert ready.status_code == 200, ready.text
    return item_id


async def test_update_can_clear_fields(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    cleared = await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"goal": None, "assignee_kind": None, "assignee_ref": None},
        headers=owner["headers"],
    )
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["goal"] is None
    assert body["assignee_kind"] is None and body["assignee_ref"] is None


async def test_update_replaces_materials(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"x\n"),
            "§3.md",
            "text/markdown",
            None,
        )
        await session.commit()
        file_id = file_row.id
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={"title": "С материалом"},
        headers=owner["headers"],
    )
    item_id = created.json()["id"]
    updated = await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"materials": [{"file_id": str(file_id), "role": "output"}]},
        headers=owner["headers"],
    )
    assert updated.status_code == 200, updated.text
    assert [m["role"] for m in updated.json()["materials"]] == ["output"]
    # Replacing with an empty list clears the links.
    emptied = await client.patch(
        f"/api/v1/projects/{project_id}/work-items/{item_id}",
        json={"materials": []},
        headers=owner["headers"],
    )
    assert emptied.json()["materials"] == []


async def test_material_kind_can_be_set(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"x\n"),
            "§3.md",
            "text/markdown",
            None,
        )
        await session.commit()
        file_id = file_row.id
    patched = await client.patch(
        f"/api/v1/projects/{project_id}/materials/{file_id}",
        json={"material_kind": "result"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200, patched.text
    grouped = await client.get(f"/api/v1/projects/{project_id}/materials", headers=owner["headers"])
    assert any(m["id"] == str(file_id) for m in grouped.json()["result"])
    assert not any(m["id"] == str(file_id) for m in grouped.json()["source"])


async def test_foreign_item_and_context_are_404(app, client, owner) -> None:
    _enable(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"x\n"),
            "§3.md",
            "text/markdown",
            None,
        )
        await session.commit()
        file_id = file_row.id
    other = await register_second_user(client)
    assert (
        await client.get(
            f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=other["headers"]
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/projects/{project_id}/materials/{file_id}/context",
            headers=other["headers"],
        )
    ).status_code == 404


async def test_run_requires_agent_assignee(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items",
        json={"title": "Без исполнителя", "status": "ready"},
        headers=owner["headers"],
    )
    item_id = created.json()["id"]
    response = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    assert response.status_code == 422


async def test_run_executes_chain_and_moves_to_review(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)

    started = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "queued"

    # The single durable executor runs the assignee + reviewer chain.
    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider) is True
    )
    detail = await client.get(
        f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=owner["headers"]
    )
    body = detail.json()
    assert body["status"] == "review"
    assert body["run_id"] is not None
    assert body["conversation_id"] is not None
    async with app.state.db.session_factory() as session:
        from app.models.chat import Conversation

        conversation = await session.get(Conversation, uuid.UUID(body["conversation_id"]))
        assert conversation is not None
        assert conversation.user_id == uuid.UUID(owner["user"]["id"])
        assert conversation.project_id == project_id
    assert "run_finished" in [e["kind"] for e in body["events"]]

    # The model finishing is not acceptance: the owner accepts explicitly.
    accepted = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/accept",
        headers=owner["headers"],
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    # Corrupt links must not expose another project's or owner's conversation.
    other_owner = await register_second_user(client)
    for account in (owner, other_owner):
        unrelated_project = await _project(app, account)
        unrelated_item = await _ready_item(client, account, unrelated_project)
        async with app.state.db.session_factory() as session:
            row = await session.get(ProjectWorkItem, uuid.UUID(unrelated_item))
            assert row is not None
            row.run_id = uuid.UUID(body["run_id"])
            row.conversation_id = uuid.UUID(body["conversation_id"])
            await session.commit()
        unrelated = await client.get(
            f"/api/v1/projects/{unrelated_project}/work-items/{unrelated_item}",
            headers=account["headers"],
        )
        assert unrelated.status_code == 200
        assert unrelated.json()["conversation_id"] is None


async def test_run_is_idempotent_while_active(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    first = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    second = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    assert first.status_code == 202 and second.status_code == 202
    assert first.json()["queue_item_id"] == second.json()["queue_item_id"]


async def test_cancel_queued_run(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    cancelled = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/cancel",
        headers=owner["headers"],
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["cancelled"] is True
    detail = await client.get(
        f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=owner["headers"]
    )
    assert detail.json()["hold"] == "cancelled"
    # The cancelled item is not claimed by the executor.
    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider)
        is False
    )


async def test_run_refuses_shared_output_material(app, client, owner) -> None:
    _enable_run(app)
    project_id = await _project(app, owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await session.get(Project, project_id)
        assert user is not None and project is not None
        file_row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _Stream(b"x\n"),
            "§3.md",
            "text/markdown",
            None,
        )
        await session.commit()
        file_id = file_row.id

    first_id = await _ready_item(
        client,
        owner,
        project_id,
        title="Писатель A",
        materials=[{"file_id": str(file_id), "role": "output"}],
    )
    second_id = await _ready_item(
        client,
        owner,
        project_id,
        title="Писатель B",
        materials=[{"file_id": str(file_id), "role": "output"}],
    )
    # A is running and owns the output material.
    started = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{first_id}/run", headers=owner["headers"]
    )
    assert started.status_code == 202, started.text
    conflict = await client.post(
        f"/api/v1/projects/{project_id}/work-items/{second_id}/run", headers=owner["headers"]
    )
    assert conflict.status_code == 422, conflict.text
    assert "material" in conflict.text


async def test_seed_is_idempotent(app, owner) -> None:
    from app.services.project_workspace_seed import SEED_STEPS, ensure_test_project

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        first = await ensure_test_project(session, email=user.email)
        second = await ensure_test_project(session, email=user.email)
        assert first.id == second.id
        count = await session.scalar(
            select(func.count(ProjectWorkItem.id)).where(ProjectWorkItem.project_id == first.id)
        )
        assert count == len(SEED_STEPS)
        member = await session.scalar(
            select(ProjectMember).where(ProjectMember.project_id == first.id)
        )
        assert member is not None and member.role == "owner"


async def test_run_fails_when_quota_exceeded(app, client, owner) -> None:
    _enable_run(app)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        user.monthly_token_limit = 0
        await session.commit()
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    assert (
        await agent_queue.process_next(app.state.db, app.state.settings, app.state.provider) is True
    )
    detail = await client.get(
        f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=owner["headers"]
    )
    assert detail.json()["hold"] == "error"
    assert "run_failed" in [e["kind"] for e in detail.json()["events"]]


async def test_run_records_provider_error(app, client, owner) -> None:
    from app.services.ai.base import ProviderError
    from app.services.project_workspace import execute_work_item_queue_item

    class _FailingProvider:
        name = "failing"

        async def complete(self, messages, model, tools=()):  # noqa: ANN001
            raise ProviderError("boom")

        async def stream(self, messages, model, tools=()):  # noqa: ANN001
            raise ProviderError("boom")
            yield  # pragma: no cover

    _enable_run(app)
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    await client.post(
        f"/api/v1/projects/{project_id}/work-items/{item_id}/run", headers=owner["headers"]
    )
    async with app.state.db.session_factory() as session:
        claimed = await agent_queue.claim_next(session, executor_id="test")
        assert claimed is not None
        queue_id = claimed.id
    await execute_work_item_queue_item(
        app.state.db, app.state.settings, _FailingProvider(), queue_id
    )
    detail = await client.get(
        f"/api/v1/projects/{project_id}/work-items/{item_id}", headers=owner["headers"]
    )
    assert detail.json()["hold"] == "error"
    assert "run_failed" in [e["kind"] for e in detail.json()["events"]]


async def test_run_requires_the_queue(app, client, owner) -> None:
    from app.services.project_workspace import start_work_item_run

    _enable(app)  # workspace on, queue off
    project_id = await _project(app, owner)
    item_id = await _ready_item(client, owner, project_id)
    async with app.state.db.session_factory() as session:
        item = await session.get(ProjectWorkItem, uuid.UUID(item_id))
        project = await session.get(Project, project_id)
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert item is not None and project is not None and user is not None
        try:
            await start_work_item_run(session, user, project, item, app.state.settings)
        except Exception as exc:  # noqa: BLE001 - the message is the contract
            assert "queue" in str(exc)
        else:  # pragma: no cover - must raise
            raise AssertionError("expected a ValidationError when the queue is disabled")
