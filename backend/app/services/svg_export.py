"""Server-side SVG -> PNG/PDF export with a hidden TTL cache (BUG-022).

Rendering happens here (cairosvg over the system cairo) instead of the
browser, which is fragile for canvas export (tainted canvas, missing
dimensions, memory limits). External resources are never fetched (cairosvg's
``unsafe=False`` default), and fonts come from the system fontconfig, so the
Docker image must ship a font with Cyrillic (DejaVu Sans).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PDF_MAGIC = b"%PDF"
_EXT = {"png": ".png", "pdf": ".pdf"}

# Per-content-hash locks collapse concurrent renders of the same input.
_cache_locks: dict[str, asyncio.Lock] = {}


class SvgExportUnavailable(RuntimeError):
    """cairosvg or the system cairo is missing; the caller maps this to a 503."""


def _render(data: bytes, fmt: str, scale: float) -> bytes:
    try:
        import cairosvg  # noqa: PLC0415 - only needed on the export path
    except Exception as exc:  # noqa: BLE001 - any import failure means unavailable
        raise SvgExportUnavailable(
            "серверный рендер SVG недоступен (нет cairosvg/system cairo)"
        ) from exc
    if fmt == "png":
        return cairosvg.svg2png(bytestring=data, scale=scale, unsafe=False)
    return cairosvg.svg2pdf(bytestring=data, unsafe=False)


def _validate(data: bytes, fmt: str) -> None:
    magic = _PNG_MAGIC if fmt == "png" else _PDF_MAGIC
    if not data.startswith(magic) or len(data) < 8:
        raise SvgExportUnavailable(f"рендер {fmt} вернул некорректный файл")


def _sweep(cache_dir: Path, ttl_hours: float) -> None:
    """Opportunistic TTL cleanup: drop cache files older than the TTL."""
    try:
        if not cache_dir.is_dir():
            return
        cutoff = time.time() - ttl_hours * 3600
        for child in cache_dir.iterdir():
            try:
                if (
                    child.is_file()
                    and child.suffix in (".png", ".pdf")
                    and child.stat().st_mtime < cutoff
                ):
                    child.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError as exc:
        logger.warning("export_cache_sweep_failed", extra={"error": str(exc)})


def _render_cached(svg: bytes, fmt: str, scale: float, cache_dir: Path) -> Path:
    """Render ``svg`` to ``fmt`` and store it under its content hash (dedup)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(svg + f":{fmt}:{scale:.3f}".encode()).hexdigest()
    path = cache_dir / f"{digest}{_EXT[fmt]}"
    if not path.is_file():
        rendered = _render(svg, fmt, scale)
        _validate(rendered, fmt)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(rendered)
        tmp.replace(path)
    return path


async def render_svg_to_file(
    svg: bytes,
    fmt: str,
    *,
    cache_dir: Path,
    ttl_hours: float,
    scale: float = 2.0,
) -> Path:
    """Render ``svg`` to ``fmt`` with dedup: identical input -> one cached file.

    The cache is hidden (never in the workspace), never counted against quotas
    and swept opportunistically on every call by TTL. Concurrent renders of the
    same input are collapsed under a per-hash lock, so the same source is
    never rendered twice.
    """
    digest = hashlib.sha256(svg + f":{fmt}:{scale:.3f}".encode()).hexdigest()
    lock = _cache_locks.setdefault(digest, asyncio.Lock())
    async with lock:
        path = await asyncio.to_thread(_render_cached, svg, fmt, scale, cache_dir)
    await asyncio.to_thread(_sweep, cache_dir, ttl_hours)
    return path
