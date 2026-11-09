from __future__ import annotations

import hashlib
import logging
import subprocess
import tempfile
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from app.core.config import Settings
from app.services.errors import NotFoundError, ServiceError, ValidationError

logger = logging.getLogger(__name__)

_VOICE_SUFFIX = ".onnx"
_JSON_TEMPLATE = ".onnx.json"
_CACHE_SIZE = 32
_CACHE_SEP = "\x00"

# (piper_path, model_path, text, output_path, timeout_seconds) -> None
# Injected so unit tests can stub out the piper subprocess.
Runner = Callable[[str, str, str, str, float], None]

_cache: OrderedDict[str, bytes] = OrderedDict()


class TTSUnavailableError(ServiceError):
    """Piper failed or is disabled; surfaced as 503, never as a 500."""

    status_code = 503
    code = "tts_unavailable"


class TTSTimeoutError(TTSUnavailableError):
    pass


def clear_tts_cache() -> None:
    """Drop cached audio, used by tests to avoid cross-test pollution."""
    _cache.clear()


def _label(voice_id: str) -> str:
    parts = voice_id.replace("_", " ").replace("-", " ").split()
    return " ".join(part.title() for part in parts)


def list_voices(settings: Settings) -> list[dict]:
    """Return [{id, label}] for voices with both .onnx and .onnx.json in the dir."""
    voices_dir = Path(settings.tts_voices_dir)
    if not voices_dir.is_dir():
        return []
    items: list[dict] = []
    for path in sorted(voices_dir.glob(f"*{_VOICE_SUFFIX}")):
        voice_id = path.name[: -len(_VOICE_SUFFIX)]
        config = path.with_name(f"{voice_id}{_JSON_TEMPLATE}")
        if not config.is_file():
            continue
        items.append({"id": voice_id, "label": _label(voice_id)})
    return items


def _run_piper(
    piper_path: str,
    model_path: str,
    text: str,
    output_path: str,
    timeout_seconds: float,
) -> None:
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [piper_path, "--model", model_path, "--output_file", output_path],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TTSTimeoutError("speech synthesis timed out") from exc
    if completed.returncode != 0:
        # Log only the tool's stderr tail for diagnosability, never the input text.
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[-300:]
        if detail:
            logger.error("piper_failed", extra={"stderr": detail})
        raise TTSUnavailableError("speech synthesis failed")


def synthesize(
    settings: Settings,
    text: str,
    voice: str | None = None,
    runner: Runner | None = None,
) -> bytes:
    """Synthesize ``text`` with the given Piper voice and return WAV bytes.

    Renamed ``voice`` default to the configured default. Validation is fail-fast:
    empty/too-long text → 422, unknown voice → 404, pipe failure/timeout → 503.
    A small in-memory LRU keyed by (voice, text) serves repeated phrases.
    ``runner`` is resolved on every call so tests can monkeypatch the subprocess.
    When ``voice`` is omitted the configured default is used.
    """
    if runner is None:
        runner = _run_piper

    if not settings.tts_enabled:
        raise TTSUnavailableError("speech synthesis is disabled")

    stripped = text.strip()
    if not stripped:
        raise ValidationError("text must not be empty")
    if len(stripped) > settings.tts_max_chars:
        raise ValidationError(f"text exceeds {settings.tts_max_chars} characters")

    voice_id = voice or settings.tts_default_voice
    available = {item["id"] for item in list_voices(settings)}
    if voice_id not in available:
        raise NotFoundError(f"voice {voice_id} is not available")

    key = hashlib.sha256(f"{voice_id}{_CACHE_SEP}{stripped}".encode()).hexdigest()
    cached = _cache.get(key)
    if cached is not None:
        _cache.move_to_end(key)
        return cached

    model_path = str(Path(settings.tts_voices_dir) / f"{voice_id}{_VOICE_SUFFIX}")
    output_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            output_path = tmp.name
        runner(
            settings.tts_piper_path,
            model_path,
            stripped,
            output_path,
            settings.tts_timeout_seconds,
        )
        data = Path(output_path).read_bytes()
    finally:
        if output_path:
            Path(output_path).unlink(missing_ok=True)

    _cache[key] = data
    _cache.move_to_end(key)
    if len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return data
