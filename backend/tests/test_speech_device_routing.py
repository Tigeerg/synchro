from __future__ import annotations

import asyncio
import base64
import uuid

from sqlalchemy import select

from app.models.user import DeviceKey


class _FakeSocket:
    """A stand-in WebSocket that records the task message it would send."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)


async def _create_device(app, client, owner, *, caps: list[str] | None = None) -> str:
    resp = await client.post("/api/v1/devices", json={"name": "Agent"}, headers=owner["headers"])
    assert resp.status_code == 201, resp.text
    device_id = resp.json()["device"]["id"]
    async with app.state.db.session_factory() as session:
        device = await session.scalar(select(DeviceKey).where(DeviceKey.id == uuid.UUID(device_id)))
        device.capabilities = caps if caps is not None else []
        await session.commit()
    return device_id


async def _set_online(app, device_id: str, socket: object = None) -> _FakeSocket:
    if socket is None:
        socket = _FakeSocket()
    app.state.agent_connections[str(device_id)] = {socket}
    return socket


# --- kind=mcp task creation + forwarding --------------------------------


async def test_create_mcp_task_stores_fields_and_forwards(app, client, owner) -> None:
    device_id = await _create_device(app, client, owner)
    fake = _FakeSocket()
    await _set_online(app, device_id, fake)

    resp = await client.post(
        "/api/v1/agent/tasks",
        json={
            "device_id": device_id,
            "kind": "mcp",
            "tool": "speech.tts",
            "arguments": {"text": "hello"},
            "timeout_seconds": 30,
        },
        headers=owner["headers"],
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["kind"] == "mcp"
    assert body["tool"] == "speech.tts"
    assert body["arguments"] == {"text": "hello"}
    assert body["argv"] == []
    assert body["status"] == "sent"

    message = fake.sent[0]
    assert message["kind"] == "mcp"
    assert message["tool"] == "speech.tts"
    assert message["arguments"] == {"text": "hello"}


async def test_mcp_task_rejects_missing_tool_arguments(client, owner) -> None:
    device_id, _ = await _create_device_and_key(client, owner)
    for payload in [
        {"device_id": device_id, "kind": "mcp", "tool": "speech.tts"},
        {"device_id": device_id, "kind": "mcp", "arguments": {"text": "hi"}},
        {"device_id": device_id, "kind": "run", "tool": "speech.tts", "argv": ["ls"]},
    ]:
        resp = await client.post("/api/v1/agent/tasks", json=payload, headers=owner["headers"])
        assert resp.status_code == 422, payload


async def _create_device_and_key(client, owner) -> tuple[str, str]:
    resp = await client.post("/api/v1/devices", json={"name": "Agent"}, headers=owner["headers"])
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["device"]["id"], body["key"]


# --- device selection helper --------------------------------------------


async def test_online_devices_filters_by_capability_and_revocation(app, client, owner) -> None:
    from app.services.agents import online_devices_for_capability

    capable = await _create_device(app, client, owner, caps=["speech.stt"])
    incapable = await _create_device(app, client, owner, caps=["speech.tts"])
    await _set_online(app, capable)
    await _set_online(app, incapable)

    async with app.state.db.session_factory() as session:
        rows = await online_devices_for_capability(
            session, owner["user"]["id"], app.state.agent_connections, "speech.stt"
        )
        assert [str(d.id) for d in rows] == [capable]
        rows = await online_devices_for_capability(
            session, owner["user"]["id"], app.state.agent_connections, "speech.tts"
        )
        assert [str(d.id) for d in rows] == [incapable]


async def test_online_devices_excludes_offline_and_revoked(app, client, owner) -> None:
    from app.services.agents import online_devices_for_capability

    await _create_device(app, client, owner, caps=["speech.stt"])  # offline device
    revoked = await _create_device(app, client, owner, caps=["speech.stt"])
    await _set_online(app, revoked)

    async with app.state.db.session_factory() as session:
        device = await session.scalar(select(DeviceKey).where(DeviceKey.id == uuid.UUID(revoked)))
        device.revoked_at = device.created_at
        await session.commit()

    async with app.state.db.session_factory() as session:
        rows = await online_devices_for_capability(
            session, owner["user"]["id"], app.state.agent_connections, "speech.stt"
        )
        # offline not connected; revoked excluded -> both absent.
        assert [str(d.id) for d in rows] == []


async def test_online_devices_is_cross_user_isolated(app, client, owner) -> None:
    from app.services.agents import online_devices_for_capability
    from tests.conftest import register_second_user

    other = await register_second_user(client)
    other_device_id = await _create_device(app, client, other, caps=["speech.stt"])
    await _set_online(app, other_device_id)

    async with app.state.db.session_factory() as session:
        rows = await online_devices_for_capability(
            session, owner["user"]["id"], app.state.agent_connections, "speech.stt"
        )
        assert rows == []


# --- routing endpoint: device path --------------------------------------


async def test_stt_routes_to_online_device(app, client, owner, monkeypatch) -> None:
    device_id = await _create_device(app, client, owner, caps=["speech.stt"])
    await _set_online(app, device_id)

    captured: dict = {}

    async def fake_dispatch(
        session, user, connections, device, tool, arguments, *, timeout_seconds
    ):
        captured["tool"] = tool
        captured["arguments"] = arguments
        return {
            "executor": "device",
            "device_id": str(device.id),
            "task_id": str(uuid.uuid4()),
            "status": "ok",
            "output": '{"text":"привет"}',
            "error": None,
        }

    monkeypatch.setattr("app.services.device_routing.dispatch_and_wait", fake_dispatch)

    resp = await client.post(
        "/api/v1/speech/device/stt",
        json={"policy": "prefer_device_then_cloud", "path": "IN/rec.wav"},
        headers=owner["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executor"] == "device"
    assert body["device_id"] == device_id
    assert body["output"] == '{"text":"привет"}'
    assert captured["tool"] == "speech.stt"
    assert captured["arguments"]["path"] == "IN/rec.wav"


async def test_tts_routes_to_online_device(app, client, owner, monkeypatch) -> None:
    device_id = await _create_device(app, client, owner, caps=["speech.tts"])
    await _set_online(app, device_id)

    captured: dict = {}

    async def fake_dispatch(
        session, user, connections, device, tool, arguments, *, timeout_seconds
    ):
        captured["tool"] = tool
        captured["arguments"] = arguments
        return {
            "executor": "device",
            "device_id": str(device.id),
            "task_id": str(uuid.uuid4()),
            "status": "ok",
            "output": '{"path":"OUT/a.wav","duration_ms":1200}',
            "error": None,
        }

    monkeypatch.setattr("app.services.device_routing.dispatch_and_wait", fake_dispatch)

    resp = await client.post(
        "/api/v1/speech/device/tts",
        json={"text": "привет", "voice": "dmitri"},
        headers=owner["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executor"] == "device"
    assert body["device_id"] == device_id
    assert captured["tool"] == "speech.tts"
    assert captured["arguments"]["text"] == "привет"


async def test_explicit_device_id_is_honored(app, client, owner, monkeypatch) -> None:
    device_id = await _create_device(app, client, owner, caps=["speech.tts"])
    await _set_online(app, device_id)

    async def fake_dispatch(
        session, user, connections, device, tool, arguments, *, timeout_seconds
    ):
        assert str(device.id) == device_id
        return {
            "executor": "device",
            "device_id": str(device.id),
            "task_id": str(uuid.uuid4()),
            "status": "ok",
            "output": "out",
            "error": None,
        }

    monkeypatch.setattr("app.services.device_routing.dispatch_and_wait", fake_dispatch)

    resp = await client.post(
        "/api/v1/speech/device/tts",
        json={"text": "hi", "device_id": device_id},
        headers=owner["headers"],
    )
    assert resp.status_code == 200
    assert resp.json()["device_id"] == device_id


async def test_poll_observes_terminal_device_result_without_mocking_dispatch(
    app, client, owner, monkeypatch
) -> None:
    """The real create_task -> apply_task_result -> poll flow must observe the
    device's terminal status and return the device result.

    Regression: ``dispatch_and_wait`` polls with a plain ``select`` on the same
    request-scoped session that ``create_task`` used. Because the session
    factory sets ``expire_on_commit=False``, the loaded task was never expired,
    so the poll never re-read ``apply_task_result``'s committed ``ok`` state:
    it spinned to the 60 s deadline and raised 503 even after the device
    succeeded. This test exercises the real poll (not a mocked
    ``dispatch_and_wait``) and asserts the device result is returned instead.
    """
    from app.services.agents import apply_task_result

    # Shrink the routing deadline so a broken poll fails the test in ~2 s
    # instead of blocking the suite for the full 60 s before asserting 503.
    monkeypatch.setattr("app.services.device_routing._ROUTE_MAX_WAIT_SECONDS", 2.0)
    monkeypatch.setattr("app.services.device_routing._POLL_INTERVAL_SECONDS", 0.02)

    device_id = await _create_device(app, client, owner, caps=["speech.tts"])

    dispatched = asyncio.Event()

    class _EventSocket(_FakeSocket):
        async def send_json(self, message: dict) -> None:
            await super().send_json(message)
            dispatched.set()

    fake = _EventSocket()
    await _set_online(app, device_id, fake)

    async def device_answers() -> None:
        # Wait until create_task has dispatched the task (the id is written to
        # the socket), then persist a terminal result from a SEPARATE session,
        # exactly as the online device reports through the WS path.
        await dispatched.wait()
        task_id = uuid.UUID(fake.sent[0]["id"])
        await asyncio.sleep(0.05)  # let dispatch enter its polling loop first
        async with app.state.db.session_factory() as session:
            await apply_task_result(
                session,
                task_id,
                status="ok",
                exit_code=0,
                output='{"path":"OUT/a.wav","duration_ms":1200}',
                error=None,
            )

    async def route_tts():
        return await client.post(
            "/api/v1/speech/device/tts",
            json={"text": "привет", "policy": "none"},
            headers=owner["headers"],
        )

    _, resp = await asyncio.gather(device_answers(), route_tts())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executor"] == "device"
    assert body["device_id"] == device_id
    assert body["status"] == "ok"
    assert body["output"] == '{"path":"OUT/a.wav","duration_ms":1200}'


# --- routing endpoint: cloud fallback -----------------------------------


async def test_tts_falls_back_to_cloud_when_no_device(app, client, owner, monkeypatch) -> None:
    async def fake_synthesize(settings, text, voice=None, **kwargs):
        return b"audiodata", "audio/wav"

    monkeypatch.setattr("app.api.routes.speech_device.synthesize_with_type", fake_synthesize)

    resp = await client.post(
        "/api/v1/speech/device/tts",
        json={"text": "привет"},
        headers=owner["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executor"] == "cloud"
    assert body["content_type"] == "audio/wav"
    assert base64.b64decode(body["audio_base64"]) == b"audiodata"
    assert body["device_id"] is None


async def test_stt_falls_back_to_cloud_with_audio(app, client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate):
        return "распознано"

    monkeypatch.setattr("app.api.routes.speech_device.recognize", fake_recognize)

    resp = await client.post(
        "/api/v1/speech/device/stt",
        json={"audio_base64": base64.b64encode(b"pcm").decode("ascii")},
        headers=owner["headers"],
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["executor"] == "cloud"
    assert resp.json()["result"] == {"text": "распознано"}


async def test_tts_policy_none_errors_without_device(app, client, owner) -> None:
    resp = await client.post(
        "/api/v1/speech/device/tts",
        json={"text": "hi", "policy": "none"},
        headers=owner["headers"],
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "speech_device_unavailable"


async def test_stt_missing_audio_and_device_is_clean_error(app, client, owner) -> None:
    resp = await client.post(
        "/api/v1/speech/device/stt",
        json={"path": "IN/rec.wav"},  # no device, no audio_base64
        headers=owner["headers"],
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "speech_device_unavailable"


# --- routing endpoint: cross-user isolation ------------------------------


async def test_other_users_device_is_never_used(app, client, owner, monkeypatch) -> None:
    from tests.conftest import register_second_user

    other = await register_second_user(client)
    other_device_id = await _create_device(app, client, other, caps=["speech.tts"])
    await _set_online(app, other_device_id)

    async def fake_synthesize(settings, text, voice=None, **kwargs):
        return b"x", "audio/wav"

    monkeypatch.setattr("app.api.routes.speech_device.synthesize_with_type", fake_synthesize)

    resp = await client.post(
        "/api/v1/speech/device/tts",
        json={"text": "hi", "device_id": other_device_id},
        headers=owner["headers"],
    )
    # The other user's device is invisible to the owner, so it is never used;
    # the request falls back to the cloud executor instead.
    assert resp.status_code == 200
    assert resp.json()["executor"] == "cloud"
    assert resp.json()["device_id"] is None
