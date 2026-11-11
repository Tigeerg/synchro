from __future__ import annotations

import uuid

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.services import tts as tts_service
from tests.conftest import PASSWORD, TEST_SECRET

VOICE_ID = "ru_RU-dmitri-medium"


def _make_voice(voices_dir) -> None:
    voices_dir.mkdir(parents=True, exist_ok=True)
    (voices_dir / f"{VOICE_ID}.onnx").write_bytes(b"onnx")
    (voices_dir / f"{VOICE_ID}.onnx.json").write_bytes(b"{}")


def _settings(tmp_path) -> Settings:
    return Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tts.db'}",
        jwt_secret=TEST_SECRET,
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        tts_voices_dir=str(tmp_path / "voices"),
        tts_piper_path="/opt/piper/piper",
    )


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    tts_service.clear_tts_cache()
    yield
    tts_service.clear_tts_cache()


class _FakeRunner:
    """Writes WAV bytes and counts invocations; configured to fail on demand."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail = False
        self.timeout = False
        self.length_scales: list[float | None] = []

    def __call__(
        self, piper_path, model_path, text, output_path, timeout_seconds, length_scale=None
    ) -> None:
        self.calls += 1
        self.length_scales.append(length_scale)
        if self.fail:
            raise tts_service.TTSUnavailableError("boom")
        if self.timeout:
            raise tts_service.TTSTimeoutError("slow")
        with open(output_path, "wb") as handle:
            handle.write(f"WAV-{text}".encode())


# --- service -------------------------------------------------------------


def test_list_voices_contains_default_voice(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    voices = tts_service.list_voices(settings)
    ids = [v["id"] for v in voices]
    assert VOICE_ID in ids
    by_id = {v["id"]: v["label"] for v in voices}
    assert by_id[VOICE_ID]


def test_list_voices_skips_missing_config(tmp_path) -> None:
    voices_dir = tmp_path / "voices"
    voices_dir.mkdir(parents=True)
    (voices_dir / f"{VOICE_ID}.onnx").write_bytes(b"onnx")  # no .onnx.json
    assert tts_service.list_voices(_settings(tmp_path)) == []


def test_synthesize_returns_wav_bytes(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    data = tts_service.synthesize(settings, "hello", runner=runner)
    assert data == b"WAV-hello"
    assert runner.calls == 1


def test_synthesize_default_voice(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    data = tts_service.synthesize(settings, "hi", runner=runner)
    assert data.startswith(b"WAV-")


def test_synthesize_empty_text_is_422(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    with pytest.raises(tts_service.ValidationError):
        tts_service.synthesize(settings, "   ", runner=_FakeRunner())


def test_synthesize_too_long_text_is_422(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    with pytest.raises(tts_service.ValidationError):
        tts_service.synthesize(settings, "a" * (settings.tts_max_chars + 1), runner=_FakeRunner())


def test_synthesize_unknown_voice_is_404(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    with pytest.raises(tts_service.NotFoundError):
        tts_service.synthesize(settings, "hi", voice="nope", runner=_FakeRunner())


def test_synthesize_piper_error_is_503(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    runner.fail = True
    with pytest.raises(tts_service.TTSUnavailableError):
        tts_service.synthesize(settings, "hi", runner=runner)


def test_synthesize_timeout_is_503(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    runner.timeout = True
    with pytest.raises(tts_service.TTSUnavailableError):
        tts_service.synthesize(settings, "hi", runner=runner)


def test_synthesize_cache_skips_second_runner_call(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    tts_service.clear_tts_cache()
    try:
        tts_service.synthesize(settings, "cached phrase", runner=runner)
        tts_service.synthesize(settings, "cached phrase", runner=runner)
        assert runner.calls == 1
    finally:
        tts_service.clear_tts_cache()


def test_synthesize_speed_passes_length_scale_to_runner(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    tts_service.clear_tts_cache()
    try:
        data = tts_service.synthesize(settings, "hello", speed=0.5, runner=runner)
    finally:
        tts_service.clear_tts_cache()
    # Piper length_scale is the inverse of the desired speed.
    assert runner.length_scales == [2.0]
    assert data == b"WAV-hello"


def test_synthesize_default_speed_leaves_length_scale_none(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    tts_service.clear_tts_cache()
    try:
        tts_service.synthesize(settings, "hi", speed=1.0, runner=runner)
    finally:
        tts_service.clear_tts_cache()
    assert runner.length_scales == [None]


def test_synthesize_cache_distinguishes_speed(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    runner = _FakeRunner()
    tts_service.clear_tts_cache()
    try:
        tts_service.synthesize(settings, "phrase", speed=1.0, runner=runner)
        tts_service.synthesize(settings, "phrase", speed=2.0, runner=runner)
    finally:
        tts_service.clear_tts_cache()
    assert runner.calls == 2


def test_run_piper_argv_includes_length_scale(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_run(argv, **kwargs) -> object:
        captured["argv"] = list(argv)

        class Completed:
            returncode = 0
            stderr = b""

        return Completed()

    monkeypatch.setattr("app.services.tts.subprocess.run", fake_run)
    _make_voice(tmp_path / "voices")
    tts_service._run_piper("/opt/piper/piper", "/voices/m.onnx", "hi", "out.wav", 30.0, 2.0)
    assert "--length_scale" in captured["argv"]
    idx = captured["argv"].index("--length_scale")
    assert captured["argv"][idx + 1] == "2"


def test_run_piper_argv_omits_length_scale_when_none(tmp_path, monkeypatch) -> None:
    captured: dict = {}

    def fake_run(argv, **kwargs) -> object:
        captured["argv"] = list(argv)

        class Completed:
            returncode = 0
            stderr = b""

        return Completed()

    monkeypatch.setattr("app.services.tts.subprocess.run", fake_run)
    _make_voice(tmp_path / "voices")
    tts_service._run_piper("/opt/piper/piper", "/voices/m.onnx", "hi", "out.wav", 30.0, None)
    assert "--length_scale" not in captured["argv"]


def test_synthesize_disabled_is_503(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _settings(tmp_path)
    settings.tts_enabled = False
    with pytest.raises(tts_service.TTSUnavailableError):
        tts_service.synthesize(settings, "hi", runner=_FakeRunner())


# --- api -----------------------------------------------------------------


@pytest.fixture
async def api(tmp_path) -> tuple[httpx.AsyncClient, dict]:
    application = create_app(_settings(tmp_path))
    await application.state.db.create_all()
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={"email": "tts@example.com", "password": PASSWORD, "display_name": "TTS"},
        )
        body = response.json()
        headers = {"Authorization": f"Bearer {body['tokens']['access_token']}"}
        yield client, headers
    await application.state.db.dispose()


async def test_voices_requires_auth(api) -> None:
    client, _headers = api
    resp = await client.get("/api/v1/speech/voices")
    assert resp.status_code == 401


async def test_voices_lists_default_voice(tmp_path, api) -> None:
    _make_voice(tmp_path / "voices")
    client, headers = api
    resp = await client.get("/api/v1/speech/voices", headers=headers)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert VOICE_ID in {v["id"] for v in items}


async def test_tts_returns_wav(tmp_path, api, monkeypatch) -> None:
    _make_voice(tmp_path / "voices")
    client, headers = api
    runner = _FakeRunner()
    monkeypatch.setattr(tts_service, "_run_piper", runner)
    resp = await client.post(
        "/api/v1/speech/tts", headers=headers, json={"text": f"unique {uuid.uuid4().hex}"}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content.startswith(b"WAV-")


async def test_tts_requires_auth(api) -> None:
    client, _headers = api
    resp = await client.post("/api/v1/speech/tts", json={"text": "hi"})
    assert resp.status_code == 401


async def test_tts_empty_text_is_422(tmp_path, api) -> None:
    _make_voice(tmp_path / "voices")
    client, headers = api
    resp = await client.post("/api/v1/speech/tts", headers=headers, json={"text": "   "})
    assert resp.status_code == 422


async def test_tts_unknown_voice_is_404(tmp_path, api) -> None:
    _make_voice(tmp_path / "voices")
    client, headers = api
    resp = await client.post(
        "/api/v1/speech/tts", headers=headers, json={"text": "hi", "voice": "nope"}
    )
    assert resp.status_code == 404


async def test_tts_piper_error_is_503(tmp_path, api, monkeypatch) -> None:
    _make_voice(tmp_path / "voices")
    client, headers = api
    runner = _FakeRunner()
    runner.fail = True
    monkeypatch.setattr(tts_service, "_run_piper", runner)
    resp = await client.post(
        "/api/v1/speech/tts", headers=headers, json={"text": f"boom {uuid.uuid4().hex}"}
    )
    assert resp.status_code == 503
