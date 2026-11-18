from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.models.stt_task import SttTask
from app.services import stt as stt_service
from app.services.stt import STTUnavailableError
from tests.conftest import TEST_SECRET, register_second_user

PCM_EVERY_BYTE_PAIRS = 100  # 200 bytes of 16-bit mono PCM


def _pcm(seconds: int, sample_rate: int = 16000) -> bytes:
    return b"\x00\x00" * (sample_rate * seconds)


async def _wait_for(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    task_id: str,
    timeout_secs: float = 5.0,
) -> dict:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_secs
    while loop.time() < deadline:
        response = await client.get(f"/api/v1/speech/stt/tasks/{task_id}", headers=headers)
        assert response.status_code == 200
        body = response.json()
        if body["status"] in ("done", "failed"):
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("task did not reach a terminal state")


# --- pure chunking / merge helpers -------------------------------------------------


def test_split_and_merge_offsets() -> None:
    from app.services.stt_tasks import build_result, split_pcm

    sample_rate = 16000
    # 70 s of audio = 2,240,000 bytes -> chunks of 30/30/10 s.
    pcm = _pcm(70, sample_rate)
    chunks = split_pcm(pcm, sample_rate, chunk_seconds=30)
    assert len(chunks) == 3
    assert chunks[0][:2] == (0, 30000)
    assert chunks[1][:2] == (30000, 60000)
    assert chunks[2][:2] == (60000, 70000)
    assert sum(len(c) for _, _, c in chunks) == len(pcm)

    # Chunk boundaries must also respect an explicit chunk-byte cap.
    capped = split_pcm(pcm, sample_rate, chunk_seconds=30, max_chunk_bytes=1000)
    assert all(len(c) <= 1000 for _, _, c in capped)

    texts = [(s, e, "abc"[i]) for i, (s, e, _) in enumerate(chunks)]
    result = build_result(texts, "ru-RU")
    assert result["language"] == "ru-RU"
    assert result["text"] == "a b c"
    assert result["segments"] == [
        {"start_ms": 0, "end_ms": 30000, "text": "a"},
        {"start_ms": 30000, "end_ms": 60000, "text": "b"},
        {"start_ms": 60000, "end_ms": 70000, "text": "c"},
    ]


def test_build_result_drops_empty_texts() -> None:
    from app.services.stt_tasks import build_result

    result = build_result([(0, 1000, ""), (1000, 2000, "привет")], "ru-RU")
    assert result["text"] == "привет"
    assert result["segments"] == [{"start_ms": 1000, "end_ms": 2000, "text": "привет"}]


# --- HTTP flow ----------------------------------------------------------------------


async def test_create_task_pending_then_done(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        assert sample_rate == 16000
        return "распознано"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)

    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x01\x02" * PCM_EVERY_BYTE_PAIRS,
    )
    assert response.status_code == 201
    created = response.json()
    assert created["status"] == "pending"
    task_id = created["task_id"]

    final = await _wait_for(client, owner["headers"], task_id)
    assert final["status"] == "done"
    assert final["error"] is None
    assert final["progress"] == 1.0
    assert final["result"]["text"] == "распознано"
    assert final["result"]["language"] == "ru-RU"
    assert final["result"]["fragment_count"] == 1
    assert final["result"]["segments"][0]["start_ms"] == 0


async def test_task_meters_stt_usage(client, owner, app, monkeypatch) -> None:
    """A completed background recognition job meters STTUsage by whole seconds."""
    from sqlalchemy import select

    from app.models.stt_usage import STTUsage

    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "распознано"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)

    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=_pcm(3),  # exactly 3 seconds of 16 kHz mono PCM
    )
    assert response.status_code == 201
    task_id = response.json()["task_id"]

    final = await _wait_for(client, owner["headers"], task_id)
    assert final["status"] == "done"

    async with app.state.db.session_factory() as session:
        rows = (await session.execute(select(STTUsage))).scalars().all()
        assert len(rows) == 1
        assert rows[0].seconds == 3
        assert str(rows[0].user_id) == owner["user"]["id"]


async def test_async_stt_meter_applies_markup(app, owner) -> None:
    """BUG-025: async STT meters at price x markup — parity with the sync path."""
    from sqlalchemy import select

    from app.models.stt_usage import STTUsage
    from app.services import stt_tasks

    app.state.settings.price_markup = 1.2
    try:
        async with app.state.db.session_factory() as session:
            await stt_tasks._meter(
                session, app.state.settings, uuid.UUID(owner["user"]["id"]), 16000, _pcm(60)
            )
        async with app.state.db.session_factory() as session:
            row = await session.scalar(select(STTUsage))
    finally:
        app.state.settings.price_markup = 1.0
    assert row is not None and row.seconds == 60
    expected = round(60 / 60 * app.state.settings.yandex_stt_price_per_minute * 1.2, 6)
    assert float(row.cost_rub) == pytest.approx(expected)


async def test_multipart_upload(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "мультипарт"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    files = {"file": ("audio.pcm", b"\x00" * 200, "application/octet-stream")}
    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        files=files,
    )
    assert response.status_code == 201
    final = await _wait_for(client, owner["headers"], response.json()["task_id"])
    assert final["status"] == "done"
    assert final["result"]["text"] == "мультипарт"


async def test_long_audio_segments_offset(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        # 30 s of 16 kHz audio = 960_000 bytes; anything shorter is the 2nd chunk.
        return "первый" if len(pcm) == 960_000 else "второй"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    # 35 s of 16 kHz mono PCM -> chunks at 0-30s and 30-35s.
    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=_pcm(35),
    )
    assert response.status_code == 201
    final = await _wait_for(client, owner["headers"], response.json()["task_id"])
    assert final["status"] == "done"
    assert final["result"]["text"] == "первый второй"
    assert final["result"]["fragment_count"] == 2
    assert final["result"]["segments"] == [
        {"start_ms": 0, "end_ms": 30000, "text": "первый"},
        {"start_ms": 30000, "end_ms": 35000, "text": "второй"},
    ]


async def test_recognize_error_marks_failed(client, owner, monkeypatch) -> None:
    async def boom(settings, pcm, sample_rate, lang=None):
        raise STTUnavailableError("yandex failed for chunk")

    monkeypatch.setattr(stt_service, "recognize", boom)
    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x00" * 200,
    )
    task_id = response.json()["task_id"]
    final = await _wait_for(client, owner["headers"], task_id)
    assert final["status"] == "failed"
    assert "yandex failed for chunk" in (final["error"] or "")
    assert final["result"] is None


async def test_cross_user_isolation(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "ok"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    second = await register_second_user(client)

    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x00" * 200,
    )
    task_id = response.json()["task_id"]

    read = await client.get(f"/api/v1/speech/stt/tasks/{task_id}", headers=second["headers"])
    assert read.status_code == 404
    delete = await client.delete(f"/api/v1/speech/stt/tasks/{task_id}", headers=second["headers"])
    assert delete.status_code == 404

    # The owner still sees their own task.
    final = await _wait_for(client, owner["headers"], task_id)
    assert final["status"] == "done"

    listing = await client.get("/api/v1/speech/stt/tasks", headers=second["headers"])
    assert listing.status_code == 200
    assert all(item["task_id"] != task_id for item in listing.json())


async def test_list_tasks_newest_first(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "x"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    for _ in range(3):
        await client.post(
            "/api/v1/speech/stt/tasks?sample_rate=16000",
            headers=owner["headers"],
            content=b"\x00" * 200,
        )
    listing = await client.get("/api/v1/speech/stt/tasks", headers=owner["headers"])
    assert listing.status_code == 200
    items = listing.json()
    # Newest first: item[1] was created after item[2].
    assert items[0]["task_id"] != items[1]["task_id"]
    assert items[0]["task_id"] in [i["task_id"] for i in items]
    assert len(items) == 3


async def test_delete_task(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "ok"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    response = await client.post(
        "/api/v1/speech/stt/tasks?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x00" * 200,
    )
    task_id = response.json()["task_id"]
    # Delete before the background job picks it up.
    deleted = await client.delete(f"/api/v1/speech/stt/tasks/{task_id}", headers=owner["headers"])
    assert deleted.status_code == 204
    gone = await client.get(f"/api/v1/speech/stt/tasks/{task_id}", headers=owner["headers"])
    assert gone.status_code == 404


async def test_upload_over_limit_becomes_failed(tmp_path) -> None:
    settings = Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'stt.db'}",
        jwt_secret=TEST_SECRET,
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model",
        stt_tasks_max_bytes=100,
    )
    application = create_app(settings)
    await application.state.db.create_all()

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        register = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "big@example.com",
                "password": "correct-horse-battery-staple",
                "display_name": "Big",
            },
        )
        assert register.status_code == 201, register.text
        headers = {"Authorization": f"Bearer {register.json()['tokens']['access_token']}"}
        response = await client.post(
            "/api/v1/speech/stt/tasks?sample_rate=16000",
            headers=headers,
            content=b"\x00" * 1000,  # way over the 100-byte cap
        )
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "failed"
        task_id = body["task_id"]
        status = await client.get(f"/api/v1/speech/stt/tasks/{task_id}", headers=headers)
        assert status.status_code == 200
        assert status.json()["status"] == "failed"
        assert "exceeds" in (status.json().get("error") or "")
    await application.state.db.dispose()


# --- temp-file cleanup at the service level ----------------------------------------


async def test_temp_file_cleanup(app, client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate, lang=None):
        return "ок"

    monkeypatch.setattr(stt_service, "recognize", fake_recognize)
    session_factory = app.state.db.session_factory

    directory = Path(tempfile.mkdtemp(prefix="synchro-stt-test-"))
    audio_path = directory / "input.pcm"
    await asyncio.to_thread(audio_path.write_bytes, b"\x00\x00" * PCM_EVERY_BYTE_PAIRS)

    task_id = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            SttTask(
                id=task_id,
                user_id=uuid.UUID(owner["user"]["id"]),
                status="pending",
                audio_path=str(audio_path),
            )
        )
        await session.commit()

    from app.services.stt_tasks import process_stt_task

    await process_stt_task(
        app.state.settings, session_factory, task_id, uuid.UUID(owner["user"]["id"]), 16000
    )

    assert not await asyncio.to_thread(audio_path.exists)
    assert not await asyncio.to_thread(directory.exists)
    async with session_factory() as session:
        task = await session.get(SttTask, task_id)
        assert task is not None
        assert task.status == "done"
        assert task.audio_path is None
        assert task.result_json["text"] == "ок"

    # A task belonging to another (real) user must not be touched by the owner.
    second = await register_second_user(client)
    other_id = uuid.uuid4()
    other_path = Path(tempfile.mkdtemp(prefix="synchro-stt-test-")) / "input.pcm"
    await asyncio.to_thread(other_path.write_bytes, b"\x00\x00")
    async with session_factory() as session:
        session.add(
            SttTask(
                id=other_id,
                user_id=uuid.UUID(second["user"]["id"]),
                status="pending",
                audio_path=str(other_path),
            )
        )
        await session.commit()
    await process_stt_task(
        app.state.settings,
        session_factory,
        other_id,
        uuid.UUID(owner["user"]["id"]),
        16000,
    )
    assert await asyncio.to_thread(other_path.exists)  # untouched (owner filter)
    async with session_factory() as session:
        other = await session.get(SttTask, other_id)
        assert other.status == "pending"
    await asyncio.to_thread(other_path.unlink, missing_ok=True)
