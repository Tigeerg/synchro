from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx

from tests.conftest import register_second_user

_FRONTMATTER_MD = """---
name: Sync Skill
description: Synced audit skill.
---
Always cite the source row.
"""


def _payload(**overrides) -> dict:
    payload: dict = {
        "name": "Sync helper",
        "instruction_body": "ALWAYS audit expenses before answering.",
        "tool_allowlist": ["get_current_time"],
        "role_key": "curator",
    }
    payload.update(overrides)
    return payload


async def _create_skill(client: httpx.AsyncClient, headers: dict, **overrides) -> dict:
    response = await client.post("/api/v1/user-skills", json=_payload(**overrides), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


class _FakeWS:
    def __init__(self) -> None:
        self.sent: list = []

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)


# --- push helper: targeting + no-op behaviour ----------------------------------


async def _make_device(app, user_id: uuid.UUID, *, revoked: bool = False):
    from app.models.user import DeviceKey

    async with app.state.db.session_factory() as session:
        device = DeviceKey(
            user_id=user_id,
            name="Test device",
            key_prefix="tp",
            key_hash="hash-" + uuid.uuid4().hex,
            revoked_at=datetime.now(UTC) if revoked else None,
        )
        session.add(device)
        await session.commit()
        await session.refresh(device)
        return device


async def test_push_to_user_devices_targets_online_device(app, owner) -> None:
    from app.services.agents import push_to_user_devices

    user_id = uuid.UUID(owner["user"]["id"])
    online = await _make_device(app, user_id)
    # A revoked device must be skipped even if it has live sockets.
    revoked = await _make_device(app, user_id, revoked=True)

    ws_online = _FakeWS()
    ws_revoked = _FakeWS()
    connections = {str(online.id): {ws_online}, str(revoked.id): {ws_revoked}}
    message = {"type": "skills_changed"}

    async with app.state.db.session_factory() as session:
        await push_to_user_devices(session, user_id, connections, message)

    assert ws_online.sent == [message]
    assert ws_revoked.sent == []


async def test_push_to_user_devices_noop_when_no_connections(app, owner) -> None:
    from app.services.agents import push_to_user_devices

    user_id = uuid.UUID(owner["user"]["id"])
    await _make_device(app, user_id)
    message = {"type": "skills_changed"}

    async with app.state.db.session_factory() as session:
        # connections=None is a no-op.
        await push_to_user_devices(session, user_id, None, message)
        # Empty connections is a no-op.
        await push_to_user_devices(session, user_id, {}, message)

    # A live socket on a device the user does not own receives nothing.
    ws = _FakeWS()
    async with app.state.db.session_factory() as session:
        await push_to_user_devices(session, user_id, {"some-other-device": {ws}}, message)
    assert ws.sent == []


# --- CRUD emits skills_changed (best-effort push) ------------------------------


async def test_crud_emits_skills_changed(client, owner, monkeypatch) -> None:
    from app.api.routes import user_skills as routes

    calls: list = []

    async def fake_push(session, user_id, connections, message):  # noqa: ANN001
        calls.append((str(user_id), message))

    monkeypatch.setattr(routes, "push_to_user_devices", fake_push)
    user_id = owner["user"]["id"]

    created = await _create_skill(client, owner["headers"])
    assert len(calls) == 1
    assert calls[0] == (user_id, {"type": "skills_changed"})

    await client.patch(
        f"/api/v1/user-skills/{created['id']}", json={"enabled": False}, headers=owner["headers"]
    )
    assert len(calls) == 2

    await client.delete(f"/api/v1/user-skills/{created['id']}", headers=owner["headers"])
    assert len(calls) == 3

    imported = await client.post(
        "/api/v1/user-skills/import",
        json={"source": "text", "text": _FRONTMATTER_MD},
        headers=owner["headers"],
    )
    assert imported.status_code == 201, imported.text
    assert len(calls) == 4
    assert all(call[1] == {"type": "skills_changed"} for call in calls)


async def test_crud_push_failure_does_not_fail_request(client, owner, monkeypatch) -> None:
    from app.api.routes import user_skills as routes

    async def boom_push(session, user_id, connections, message) -> None:  # noqa: ANN001
        raise RuntimeError("push failed")

    monkeypatch.setattr(routes, "push_to_user_devices", boom_push)
    response = await client.post("/api/v1/user-skills", json=_payload(), headers=owner["headers"])
    assert response.status_code == 201, response.text


# --- summary / diff HTTP endpoints ---------------------------------------------


async def test_summary_scoped_by_user(client, owner) -> None:
    first = await _create_skill(client, owner["headers"])
    second = await _create_skill(client, owner["headers"], name="Second skill")

    other = await register_second_user(client)
    empty = await client.get("/api/v1/user-skills/summary", headers=other["headers"])
    assert empty.status_code == 200
    assert empty.json() == {"items": []}

    summary = await client.get("/api/v1/user-skills/summary", headers=owner["headers"])
    assert summary.status_code == 200
    items = summary.json()["items"]
    keys = {item["key"] for item in items}
    assert first["key"] in keys
    assert second["key"] in keys
    assert sum(item["key"] == first["key"] for item in items) == 1
    assert {"key", "updated_at"} == set(items[0].keys())


async def test_diff_no_since_puts_everything_in_added(client, owner) -> None:
    created = await _create_skill(client, owner["headers"])
    response = await client.get("/api/v1/user-skills/diff", headers=owner["headers"])
    assert response.status_code == 200
    body = response.json()
    assert body["updated"] == []
    assert body["removed"] == []
    keys = {item["key"] for item in body["added"]}
    assert created["key"] in keys
    assert "server_time" in body


async def test_diff_since_between_created_and_updated(app, client, owner) -> None:
    from app.models.user_skill import UserSkill

    created = await _create_skill(client, owner["headers"])
    skill_id = uuid.UUID(created["id"])
    # SQLite ``func.now()`` truncates to whole seconds, so a rapid create+patch
    # would leave created_at == updated_at. Bump updated_at explicitly to prove
    # the ``updated`` branch (server-side timestamp ordering is what the diff
    # relies on regardless of backend precision).
    created_at = datetime.fromisoformat(created["created_at"])
    future_updated = created_at + timedelta(seconds=2)
    async with app.state.db.session_factory() as session:
        row = await session.get(UserSkill, skill_id)
        assert row is not None
        row.updated_at = future_updated
        await session.commit()

    response = await client.get(
        "/api/v1/user-skills/diff",
        params={"since": created["created_at"]},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    body = response.json()
    added_keys = {item["key"] for item in body["added"]}
    updated_keys = {item["key"] for item in body["updated"]}
    assert created["key"] in updated_keys
    assert created["key"] not in added_keys


async def test_diff_never_includes_instruction_body(client, owner) -> None:
    await _create_skill(
        client, owner["headers"], instruction_body="SECRET_BODY_MARKER do not leak."
    )
    response = await client.get("/api/v1/user-skills/diff", headers=owner["headers"])
    assert response.status_code == 200
    body = response.json()
    for item in body["added"] + body["updated"]:
        assert "instruction_body" not in item
        assert "SECRET_BODY_MARKER" not in item
        assert {
            "key",
            "name",
            "description",
            "role_key",
            "user_role_key",
            "tool_allowlist",
            "enabled",
            "updated_at",
        } <= set(item.keys())


# --- WS get_diff arm -----------------------------------------------------------


async def test_get_diff_arm_sends_skills_diff(monkeypatch) -> None:
    from app.api.routes import agent as agent_routes

    recorded_since: list = []

    async def fake_build(session, user_id, since):  # noqa: ANN001
        recorded_since.append((str(user_id), since))
        return {
            "added": [],
            "updated": [],
            "removed": [],
            "server_time": "2026-01-01T00:00:00+00:00",
        }

    monkeypatch.setattr(agent_routes, "build_skill_diff", fake_build)
    ws = _FakeWS()
    device = SimpleNamespace(user_id=uuid.UUID(int=1))
    await agent_routes._handle_client_message(
        None, device, ws, {"type": "get_diff", "since": "2020-01-01T00:00:00+00:00"}
    )
    assert recorded_since == [(str(device.user_id), "2020-01-01T00:00:00+00:00")]
    assert len(ws.sent) == 1
    assert ws.sent[0]["type"] == "skills_diff"
    assert ws.sent[0]["server_time"] == "2026-01-01T00:00:00+00:00"


async def test_get_diff_arm_absent_since_passes_none(monkeypatch) -> None:
    from app.api.routes import agent as agent_routes

    captured = {}

    async def fake_build(session, user_id, since):  # noqa: ANN001
        captured["since"] = since
        return {"added": [], "updated": [], "removed": [], "server_time": "x"}

    monkeypatch.setattr(agent_routes, "build_skill_diff", fake_build)
    ws = _FakeWS()
    device = SimpleNamespace(user_id=uuid.UUID(int=1))
    await agent_routes._handle_client_message(None, device, ws, {"type": "get_diff", "since": ""})
    assert captured["since"] is None
    assert ws.sent[0]["type"] == "skills_diff"
