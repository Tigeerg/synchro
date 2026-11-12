from __future__ import annotations

import uuid
from urllib.parse import parse_qs

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.services import tts as tts_service
from tests.conftest import PASSWORD, TEST_SECRET
from tests.test_tts import VOICE_ID, _make_voice


def _yandex_settings(tmp_path) -> Settings:
    return Settings(
        environment="test",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tts_y.db'}",
        jwt_secret=TEST_SECRET,
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        tts_voices_dir=str(tmp_path / "voices"),
        tts_piper_path="/opt/piper/piper",
        yandex_tts_api_key="secret-key-123",
        yandex_tts_folder_id="folder-abc",
        price_markup=1.0,
    )


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    tts_service.clear_tts_cache()
    yield
    tts_service.clear_tts_cache()


# --- voices ---------------------------------------------------------------


def test_list_voices_omits_yandex_when_not_configured(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    settings.yandex_tts_api_key = None
    settings.yandex_tts_folder_id = None
    ids = {v["id"] for v in tts_service.list_voices(settings)}
    assert VOICE_ID in ids
    assert not any(v.startswith("yandex:") for v in ids)


def test_list_voices_requires_both_key_and_folder(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    settings.yandex_tts_folder_id = None
    ids = {v["id"] for v in tts_service.list_voices(settings)}
    assert not any(v.startswith("yandex:") for v in ids)


def test_list_voices_adds_yandex_when_configured(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    voices = tts_service.list_voices(settings, yandex=True)
    ids = [v["id"] for v in voices]
    assert VOICE_ID in ids
    assert "yandex:ermil" in ids
    by_id = {v["id"]: v["label"] for v in voices}
    assert by_id["yandex:ermil"] == "Яндекс: ermil"


# --- tts (service) --------------------------------------------------------


async def test_yandex_synthesize_posts_correct_request(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["data"] = request.content.decode()
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    client = _mock_client(handler)
    try:
        audio, content_type = await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client
        )
    finally:
        await client.aclose()

    assert audio == b"YANDEX-AUDIO"
    assert content_type == "audio/mpeg"
    assert seen["method"] == "POST"
    assert seen["url"] == settings.yandex_tts_endpoint
    assert seen["auth"] == "Api-Key secret-key-123"
    body = parse_qs(seen["data"])
    assert body.get("text") == ["привет"]
    assert body.get("lang") == ["ru-RU"]
    assert body.get("voice") == ["ermil"]
    assert body.get("format") == ["mp3"]
    assert body.get("folderId") == ["folder-abc"]


async def test_yandex_speed_included_in_posted_data(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["data"] = request.content.decode()
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    client = _mock_client(handler)
    try:
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client, speed=0.5
        )
    finally:
        await client.aclose()
    body = parse_qs(seen["data"])
    assert body.get("speed") == ["0.5"]


@pytest.mark.parametrize("speed", [None, 1.0])
async def test_yandex_default_speed_omits_field(tmp_path, speed) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["data"] = request.content.decode()
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    client = _mock_client(handler)
    try:
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client, speed=speed
        )
    finally:
        await client.aclose()
    body = parse_qs(seen["data"])
    assert "speed" not in body


async def test_yandex_cache_distinguishes_speed(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, content=b"AUD")

    client = _mock_client(handler)
    try:
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client, speed=1.0
        )
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client, speed=2.0
        )
    finally:
        await client.aclose()
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [("mp3", "audio/mpeg"), ("oggopus", "audio/ogg"), ("lpcm", "audio/wav")],
)
async def test_yandex_content_type_per_format(tmp_path, fmt, expected) -> None:
    settings = _yandex_settings(tmp_path)
    settings.yandex_tts_format = fmt  # type: ignore[assignment]

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"AUD")

    client = _mock_client(handler)
    try:
        _audio, content_type = await tts_service.synthesize_with_type(
            settings, "hi", voice="yandex:alena", http_client=client
        )
    finally:
        await client.aclose()
    assert content_type == expected


async def test_yandex_http_error_is_503(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"upstream error")

    client = _mock_client(handler)
    try:
        with pytest.raises(tts_service.TTSUnavailableError):
            await tts_service.synthesize_with_type(
                settings, "hi", voice="yandex:ermil", http_client=client
            )
    finally:
        await client.aclose()


async def test_yandex_timeout_is_503(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow provider")

    client = _mock_client(handler)
    try:
        with pytest.raises(tts_service.TTSUnavailableError):
            await tts_service.synthesize_with_type(
                settings, "hi", voice="yandex:ermil", http_client=client
            )
    finally:
        await client.aclose()


async def test_yandex_unknown_voice_is_404(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)
    client = _mock_client(lambda request: httpx.Response(200, content=b"AUD"))
    try:
        with pytest.raises(tts_service.NotFoundError):
            await tts_service.synthesize_with_type(
                settings, "hi", voice="yandex:unknown", http_client=client
            )
    finally:
        await client.aclose()


async def test_yandex_not_configured_is_503(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)
    settings.yandex_tts_api_key = None
    client = _mock_client(lambda request: httpx.Response(200, content=b"AUD"))
    try:
        with pytest.raises(tts_service.TTSUnavailableError):
            await tts_service.synthesize_with_type(
                settings, "hi", voice="yandex:ermil", http_client=client
            )
    finally:
        await client.aclose()


async def test_yandex_cache_skips_second_call(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)
    calls = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, content=b"AUD")

    client = _mock_client(handler)
    try:
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client
        )
        await tts_service.synthesize_with_type(
            settings, "привет", voice="yandex:ermil", http_client=client
        )
    finally:
        await client.aclose()
    assert calls["n"] == 1


async def test_yandex_usage_sink_reports_on_cache_miss_only(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"AUD")

    client = _mock_client(handler)
    reports: list[tuple[str, str, int, float]] = []

    async def sink(provider: str, voice: str, chars: int, cost: float) -> None:
        reports.append((provider, voice, chars, cost))

    try:
        await tts_service.synthesize_with_type(
            settings,
            "abc",
            voice="yandex:ermil",
            http_client=client,
            on_synthesized=sink,
        )
        # Identical request is served from cache -> no real synthesis -> no report.
        await tts_service.synthesize_with_type(
            settings,
            "abc",
            voice="yandex:ermil",
            http_client=client,
            on_synthesized=sink,
        )
    finally:
        await client.aclose()

    assert len(reports) == 1
    provider, voice, chars, cost = reports[0]
    assert provider == "yandex"
    assert voice == "ermil"
    assert chars == 3
    assert cost == pytest.approx(
        round(3 * settings.yandex_tts_price_per_million / 1_000_000, 6), rel=1e-6
    )


async def test_piper_path_unbroken_via_with_type(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    calls = {"n": 0}

    def fake_runner(
        piper_path, model_path, text, output_path, timeout_seconds, length_scale=None
    ) -> None:
        calls["n"] += 1
        with open(output_path, "wb") as handle:
            handle.write(f"WAV-{text}".encode())

    tts_service.clear_tts_cache()
    try:
        audio, content_type = await tts_service.synthesize_with_type(
            settings, "hi", voice=VOICE_ID, runner=fake_runner
        )
    finally:
        tts_service.clear_tts_cache()
    assert audio.startswith(b"WAV-")
    assert content_type == "audio/wav"
    assert calls["n"] == 1


def test_list_voices_omits_yandex_by_default(tmp_path) -> None:
    """Yandex voices are excluded unless the caller opts in (owner-only gate)."""
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    ids = [v["id"] for v in tts_service.list_voices(settings)]
    assert VOICE_ID in ids
    assert not any(v.startswith("yandex:") for v in ids)


def test_piper_disabled_hides_voices(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    settings.tts_piper_enabled = False
    ids = [v["id"] for v in tts_service.list_voices(settings, yandex=True)]
    assert VOICE_ID not in ids
    assert "yandex:ermil" in ids


def test_piper_disabled_blocks_synthesis(tmp_path) -> None:
    _make_voice(tmp_path / "voices")
    settings = _yandex_settings(tmp_path)
    settings.tts_piper_enabled = False
    with pytest.raises(tts_service.TTSUnavailableError):
        tts_service.synthesize(settings, "hi", runner=lambda *_, **__: None)


async def test_yandex_denied_when_not_allowed(tmp_path) -> None:
    settings = _yandex_settings(tmp_path)
    client = _mock_client(lambda request: httpx.Response(200, content=b"AUD"))
    try:
        with pytest.raises(tts_service.TTSUnavailableError):
            await tts_service.synthesize_with_type(
                settings,
                "hi",
                voice="yandex:ermil",
                http_client=client,
                allow_yandex=False,
            )
    finally:
        await client.aclose()


async def test_yandex_synthesize_requires_owner(tmp_path, api, monkeypatch) -> None:
    """A non-owner account must not see or use Yandex server voices."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"AUD")

    monkeypatch.setattr(tts_service, "_build_client", lambda settings: _mock_client(handler))
    client, headers = api

    # The fixture's first user is auto-promoted to owner; register a second user
    # to exercise the non-owner restriction.
    second = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "plain@example.com",
                "password": PASSWORD,
                "display_name": "Plain",
            },
        )
    ).json()
    plain_headers = {"Authorization": f"Bearer {second['tokens']['access_token']}"}

    voices = (await client.get("/api/v1/speech/voices", headers=plain_headers)).json()
    assert not any(v.startswith("yandex:") for v in [i["id"] for i in voices["items"]])

    resp = await client.post(
        "/api/v1/speech/tts",
        headers=plain_headers,
        json={"text": "hi", "voice": "yandex:ermil"},
    )
    assert resp.status_code == 503

    # --- tts (api) ------------------------------------------------------------


@pytest.fixture
async def api(tmp_path) -> tuple[httpx.AsyncClient, dict]:
    application = create_app(_yandex_settings(tmp_path))
    await application.state.db.create_all()
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={"email": "ttsy@example.com", "password": PASSWORD, "display_name": "TTSY"},
        )
        body = response.json()
        headers = {"Authorization": f"Bearer {body['tokens']['access_token']}"}
        yield client, headers
    await application.state.db.dispose()


async def test_tts_yandex_returns_mp3_via_route(tmp_path, api, monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    def build_client(settings) -> httpx.AsyncClient:
        return _mock_client(handler)

    monkeypatch.setattr(tts_service, "_build_client", build_client)
    client, headers = api
    resp = await client.post(
        "/api/v1/speech/tts",
        headers=headers,
        json={"text": f"привет {uuid.uuid4().hex}", "voice": "yandex:ermil"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/mpeg"
    assert b'inline; filename="speech.mp3"' in resp.headers["content-disposition"].encode()
    assert resp.content == b"YANDEX-AUDIO"


@pytest.mark.parametrize("speed", [0.1, 1.0, 3.0])
async def test_tts_route_accepts_speed(tmp_path, api, monkeypatch, speed) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    def build_client(settings) -> httpx.AsyncClient:
        return _mock_client(handler)

    monkeypatch.setattr(tts_service, "_build_client", build_client)
    client, headers = api
    resp = await client.post(
        "/api/v1/speech/tts",
        headers=headers,
        json={"text": f"привет {uuid.uuid4().hex}", "voice": "yandex:ermil", "speed": speed},
    )
    assert resp.status_code == 200


@pytest.mark.parametrize("speed", [0.05, 3.5])
async def test_tts_route_rejects_out_of_range_speed(tmp_path, api, speed) -> None:
    client, headers = api
    resp = await client.post(
        "/api/v1/speech/tts",
        headers=headers,
        json={"text": "hi", "voice": "yandex:ermil", "speed": speed},
    )
    assert resp.status_code == 422


async def test_speech_usage_endpoint_aggregates_real_synthesis(tmp_path, api, monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"YANDEX-AUDIO")

    def build_client(settings) -> httpx.AsyncClient:
        return _mock_client(handler)

    monkeypatch.setattr(tts_service, "_build_client", build_client)
    client, headers = api

    text = f"hello {uuid.uuid4().hex}"
    first = await client.post(
        "/api/v1/speech/tts",
        headers=headers,
        json={"text": text, "voice": "yandex:ermil"},
    )
    assert first.status_code == 200
    # Same text again -> cache hit -> not billed again.
    second = await client.post(
        "/api/v1/speech/tts",
        headers=headers,
        json={"text": text, "voice": "yandex:ermil"},
    )
    assert second.status_code == 200

    usage = (await client.get("/api/v1/speech/usage", headers=headers)).json()
    assert usage["characters"] == len(text)
    assert usage["month_characters"] == len(text)
    assert usage["cost_rub"] > 0
    assert usage["month_cost_rub"] == pytest.approx(usage["cost_rub"], rel=1e-6)
