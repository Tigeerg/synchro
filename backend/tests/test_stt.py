from __future__ import annotations

import uuid

import httpx
import pytest

from app.core.config import Settings
from app.services.stt import STTUnavailableError, recognize
from tests.conftest import TEST_SECRET


def _settings(**overrides: object) -> Settings:
    base = {
        "environment": "test",
        "jwt_secret": TEST_SECRET,
        "yandex_tts_api_key": "stt-key",
        "yandex_tts_folder_id": "folder-1",
        "price_markup": 1.0,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


async def test_recognize_returns_text() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body_len"] = len(request.content)
        return httpx.Response(200, json={"result": " привет мир "})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        text = await recognize(_settings(), b"\x00\x00" * 100, 16000, client=client)
    finally:
        await client.aclose()

    assert text == "привет мир"
    assert seen["auth"] == "Api-Key stt-key"
    assert "format=lpcm" in seen["url"] and "sampleRateHertz=16000" in seen["url"]
    assert seen["body_len"] == 200


async def test_recognize_empty_audio_returns_empty() -> None:
    assert await recognize(_settings(), b"", 16000) == ""


async def test_recognize_not_configured() -> None:
    settings = _settings(stt_enabled=False)
    with pytest.raises(STTUnavailableError):
        await recognize(settings, b"\x00\x00", 16000)


async def test_recognize_too_long() -> None:
    settings = _settings(stt_max_bytes=10)
    with pytest.raises(STTUnavailableError):
        await recognize(settings, b"\x00" * 20, 16000)


async def test_recognize_http_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(STTUnavailableError):
            await recognize(_settings(), b"\x00\x00", 16000, client=client)
    finally:
        await client.aclose()


async def test_stt_route_returns_text(client, owner, monkeypatch) -> None:
    async def fake_recognize(settings, pcm, sample_rate):
        assert pcm == b"\x01\x02"
        assert sample_rate == 16000
        return "распознано"

    monkeypatch.setattr("app.api.routes.speech.recognize", fake_recognize)
    response = await client.post(
        "/api/v1/speech/stt?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x01\x02",
    )
    assert response.status_code == 200
    assert response.json()["text"] == "распознано"


async def test_stt_capabilities_route(client, owner) -> None:
    response = await client.get("/api/v1/speech/stt", headers=owner["headers"])
    assert response.status_code == 200
    body = response.json()
    assert "enabled" in body
    assert body["sample_rate"] == 16000


async def test_post_stt_records_stt_usage(client, owner, app, monkeypatch) -> None:
    """A real STT call meters the user's speech-recognition spend by seconds."""
    from sqlalchemy import select

    from app.models.stt_usage import STTUsage

    async def fake_recognize(settings, pcm, sample_rate):
        return "распознано"

    monkeypatch.setattr("app.api.routes.speech.recognize", fake_recognize)
    # 3 seconds of 16 kHz mono PCM = 3 * 16000 samples * 2 bytes = 48000 byte-pairs.
    response = await client.post(
        "/api/v1/speech/stt?sample_rate=16000",
        headers=owner["headers"],
        content=b"\x00\x00" * 48000,
    )
    assert response.status_code == 200
    assert response.json()["text"] == "распознано"

    async with app.state.db.session_factory() as session:
        rows = (await session.execute(select(STTUsage))).scalars().all()
        assert len(rows) == 1
        assert rows[0].seconds == 3
        assert str(rows[0].user_id) == owner["user"]["id"]
        # 3 s of audio at the configured per-minute price (0.61 ₽/min, markup 1.0).
        assert float(rows[0].cost_rub) == pytest.approx(3 / 60 * 0.61, rel=1e-6)


async def test_record_stt_usage_computes_cost_from_per_minute_price() -> None:
    from app.services.stt_usage import record_stt_usage, stt_seconds_from_pcm

    assert stt_seconds_from_pcm(b"\x00\x00" * 32000, 16000) == 2
    assert stt_seconds_from_pcm(b"", 16000) == 0
    assert stt_seconds_from_pcm(b"\x00\x00", 0) == 0

    settings = _settings(yandex_stt_price_per_minute=30.0)

    class _FakeSession:
        def __init__(self) -> None:
            self.added = None
            self.committed = False

        def add(self, obj) -> None:
            self.added = obj

        async def commit(self) -> None:
            self.committed = True

        async def rollback(self) -> None:
            pass

    session = _FakeSession()
    await record_stt_usage(session, settings, uuid.uuid4(), 120)  # type: ignore[arg-type]
    assert session.committed
    assert session.added.seconds == 120
    # 120 s / 60 s * 30 RUB/min = 60 RUB.
    assert float(session.added.cost_rub) == 60.0
