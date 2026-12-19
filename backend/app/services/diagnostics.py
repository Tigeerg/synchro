from __future__ import annotations

import io
import json
import math
import re
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from app.schemas.diagnostics import (
    DiagnosticsHistory,
    DiagnosticsPeaks,
    DiagnosticsSample,
    DiagnosticsSnapshot,
)
from app.services.errors import NotFoundError, ValidationError

# Allowed log services. Kept in an explicit tuple so no user-supplied path ever
# reaches the filesystem; anything else is rejected before any IO.
DIAGNOSTIC_SERVICES = ("backend", "web", "caddy")

_LOG_FILENAMES = {service: f"{service}.log" for service in DIAGNOSTIC_SERVICES}
_STATS_FILENAME = "stats.json"
_MANIFEST_FILENAME = "manifest.json"

# Redaction rules. Order matters: specific SYNCHRO_* env secrets and bearer
# tokens are masked before the generic key=value pass so the value itself never
# survives. The long-token passes are a final belt for keys the generic regex
# does not know (e.g. hex/base64 blobs without a labelled key).
_ENV_SECRET_RE = re.compile(
    r"(?i)\b(SYNCHRO_[A-Z0-9_]*(?:KEY|SECRET|PASSWORD|TOKEN)[A-Z0-9_]*=)(\S+)"
)
_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)([A-Za-z0-9._~+/\-]+=*)")
_SECRET_KEY_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key|client[_-]?secret|authorization)\b"
    r"(\s*[:=]\s*)(\S+)"
)
_LONG_HEX_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
_LONG_B64_RE = re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b")
# Bare URL-safe base64 tokens (e.g. a JWT whose segment appears without a
# "Bearer"/key prefix). Uses word boundaries so 40+ run stays a contiguous token
# and short identifiers/words are never caught.
_BARE_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_-]{40,}\b")


def redact_text(text: str) -> str:
    """Mask secrets (passwords, tokens, keys, bearer headers) in log text."""
    redacted = _ENV_SECRET_RE.sub(r"\1***", text)
    redacted = _BEARER_RE.sub(r"\1***", redacted)
    redacted = _SECRET_KEY_RE.sub(r"\1\2***", redacted)
    redacted = _LONG_HEX_RE.sub("***", redacted)
    redacted = _LONG_B64_RE.sub("***", redacted)
    redacted = _BARE_TOKEN_RE.sub("***", redacted)
    return redacted


def _resolve_diagnostics_dir(base: str) -> Path:
    """Resolve the diagnostics root, failing fast with a human-readable error."""
    if not base or not base.strip():
        raise NotFoundError("diagnostics directory is not configured")
    root = Path(base).expanduser().resolve()
    if not root.is_dir():
        raise NotFoundError("diagnostics directory not found")
    return root


def _safe_read(root: Path, relative: str) -> bytes:
    """Read a file below root, refusing any path that escapes the tree."""
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise NotFoundError("path outside diagnostics directory") from exc
    if not target.is_file():
        raise NotFoundError("diagnostics file not found")
    try:
        return target.read_bytes()
    except OSError as exc:
        raise NotFoundError("diagnostics file is not readable") from exc


def _parse_iso(iso: str) -> datetime:
    normalized = iso.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def build_snapshot(
    diagnostics_dir: str, stale_seconds: int, now: datetime | None = None
) -> DiagnosticsSnapshot:
    """Read stats.json and build the snapshot, marking it stale when too old.

    Malformed/unfinished snapshots (bad JSON, wrong shape) turn into a clear 422
    instead of a 500 so the owner can see the server is up but its snapshot is
    broken rather than guessing from an internal error.
    """
    root = _resolve_diagnostics_dir(diagnostics_dir)
    try:
        data = json.loads(_safe_read(root, _STATS_FILENAME).decode("utf-8"))
        collected = _parse_iso(str(data.get("collected_at", "")))
    except (json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
        raise ValidationError("diagnostics snapshot is malformed or incomplete") from exc
    now = now or datetime.now(UTC)
    stale = (now - collected) > timedelta(seconds=stale_seconds)
    data.pop("stale", None)
    try:
        return DiagnosticsSnapshot.model_validate({**data, "stale": stale})
    except PydanticValidationError as exc:
        raise ValidationError("diagnostics snapshot is malformed or incomplete") from exc


def build_worker_warning(stats: dict) -> str | None:
    """Return a clear warning when parser workers are at/near their limit."""
    limit = max(1, int(stats.get("limit") or 1))
    active = int(stats.get("active") or 0)
    waiting = int(stats.get("waiting") or 0)
    if active >= limit or waiting >= limit:
        return (
            f"Воркеры обработки файлов на пределе: активных {active} из {limit}, "
            f"ожидают {waiting}. Возможны отказы «сервер занят»."
        )
    return None


def load_service_log(diagnostics_dir: str, service: str, lines: int = 200) -> tuple[str, str]:
    """Return (service, redacted tail) for one allowed service, at most 1000 lines."""
    if service not in DIAGNOSTIC_SERVICES:
        raise NotFoundError("unknown diagnostics log service")
    root = _resolve_diagnostics_dir(diagnostics_dir)
    filename = _LOG_FILENAMES[service]
    raw = _safe_read(root, f"logs/{filename}").decode("utf-8")
    tail_lines = "\n".join(raw.splitlines()[-lines:])
    return service, redact_text(tail_lines)


def _build_manifest(data: bytes, log_bytes: dict[str, bytes]) -> bytes:
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "snapshot_bytes": len(data),
        "files": [
            {
                "name": f"logs/{filename}",
                "bytes": len(content),
            }
            for filename, content in sorted(log_bytes.items())
        ],
    }
    return json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")


def build_bundle(diagnostics_dir: str, stale_seconds: int) -> tuple[bytes, str]:
    """Collect a redacted ZIP (stats.json, logs, manifest) without secrets."""
    root = _resolve_diagnostics_dir(diagnostics_dir)
    snapshot = build_snapshot(diagnostics_dir, stale_seconds)

    stats_bytes = json.dumps(snapshot.model_dump(mode="json"), indent=2, ensure_ascii=False).encode(
        "utf-8"
    )

    log_bytes: dict[str, bytes] = {}
    for service in DIAGNOSTIC_SERVICES:
        filename = _LOG_FILENAMES[service]
        relative = f"logs/{filename}"
        try:
            raw = _safe_read(root, relative).decode("utf-8")
        except NotFoundError:
            continue
        log_bytes[filename] = redact_text(raw).encode("utf-8")

    manifest_bytes = _build_manifest(stats_bytes, log_bytes)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_STATS_FILENAME, stats_bytes)
        for filename, content in sorted(log_bytes.items()):
            archive.writestr(f"logs/{filename}", content)
        archive.writestr(_MANIFEST_FILENAME, manifest_bytes)

    archive_name = datetime.now(UTC).strftime("synchro-diagnostics-%Y%m%d-%H%M%S.zip")
    return buffer.getvalue(), archive_name


_HISTORY_FILENAME = "history.jsonl"
# Same metric set as DiagnosticsPeaks; used for both peak detection and the
# per-bucket "severity" used when downsampling so spikes are not averaged away.
_PEAK_KEYS = (
    "load1",
    "load5",
    "load15",
    "cpu_percent",
    "memory_percent",
    "disk_percent",
    "container_cpu_max",
)


def _zero_peaks() -> DiagnosticsPeaks:
    return DiagnosticsPeaks(
        load1=0.0,
        load5=0.0,
        load15=0.0,
        cpu_percent=0.0,
        memory_percent=0.0,
        disk_percent=0.0,
        container_cpu_max=0.0,
    )


def build_history(diagnostics_dir: str, hours: int, points: int) -> DiagnosticsHistory:
    """Read history.jsonl and return peaks + series downsampled to points.

    Broken/empty history degrades to empty samples and zero peaks instead of
    raising, so the owner sees a working page rather than a 500. Only the fixed
    history.jsonl is read; no user-supplied path reaches the filesystem.
    """
    root = _resolve_diagnostics_dir(diagnostics_dir)
    history = root / _HISTORY_FILENAME
    now = datetime.now(UTC)
    samples: list[DiagnosticsSample] = []
    if history.is_file():
        try:
            raw_lines = history.read_text(encoding="utf-8").splitlines()
        except OSError:
            raw_lines = []
        cutoff = now - timedelta(hours=hours)
        for line in raw_lines:
            try:
                data = json.loads(line)
                if not isinstance(data, dict):
                    continue
                t = _parse_iso(str(data.get("t", "")))
                sample = DiagnosticsSample.model_validate({**data, "t": t.isoformat()})
            except (json.JSONDecodeError, ValueError, TypeError, KeyError, PydanticValidationError):
                continue
            if t >= cutoff:
                samples.append(sample)

    if not samples:
        return DiagnosticsHistory(hours=hours, points=points, samples=[], peaks=_zero_peaks())

    raw = [s.model_dump() for s in samples]
    peaks = DiagnosticsPeaks(**{key: max(float(d[key]) for d in raw) for key in _PEAK_KEYS})

    # Downsample to at most `points`, taking the bucket maximum so bursts survive.
    if len(samples) <= points:
        kept = samples
    else:
        bucket = math.ceil(len(samples) / points)

        def severity(sample: DiagnosticsSample) -> float:
            return max(float(getattr(sample, key)) for key in _PEAK_KEYS)

        kept = [max(samples[i : i + bucket], key=severity) for i in range(0, len(samples), bucket)]

    return DiagnosticsHistory(hours=hours, points=points, samples=kept, peaks=peaks)
