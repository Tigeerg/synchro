"""BUG-022: server-side SVG -> PNG/PDF export with a hidden TTL cache.

Rendering requires cairosvg over a system cairo; on machines without it the
render tests are skipped (CI and the Docker image install libcairo2).
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.chat import Conversation
from app.models.user import User
from app.services.attachments import attach_file
from app.services.file_versions import _BytesStream
from app.services.svg_export import _sweep, render_svg_to_file
from app.services.workspace import create_file
from tests.conftest import register_second_user
from tests.test_chat import create_conversation

try:  # pragma: no cover - exercised by CI/Docker, skipped on bare Windows
    import cairosvg  # noqa: F401

    _HAS_CAIRO = True
except Exception:  # noqa: BLE001 - any import failure means no cairo
    _HAS_CAIRO = False

requires_cairo = pytest.mark.skipif(not _HAS_CAIRO, reason="cairosvg/system cairo not available")

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80" '
    'viewBox="0 0 120 80"><rect x="10" y="10" width="100" height="40" '
    'rx="6" fill="#eef2ff"/><text x="20" y="35" font-size="12" '
    'fill="#1f2937">Схема тест</text></svg>'
).encode()


def _cairo_dir(tmp_path: Path) -> Path:
    return tmp_path / "exports"


# --- renderer ---------------------------------------------------------------


@requires_cairo
async def test_render_png_and_pdf_have_valid_magic(tmp_path) -> None:
    png = await render_svg_to_file(
        _SVG, "png", cache_dir=_cairo_dir(tmp_path), ttl_hours=24, scale=2.0
    )
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    pdf = await render_svg_to_file(
        _SVG, "pdf", cache_dir=_cairo_dir(tmp_path), ttl_hours=24, scale=2.0
    )
    assert pdf.read_bytes().startswith(b"%PDF")


@requires_cairo
async def test_render_dedups_identical_input(tmp_path) -> None:
    cache = _cairo_dir(tmp_path)
    first = await render_svg_to_file(_SVG, "png", cache_dir=cache, ttl_hours=24, scale=2.0)
    second = await render_svg_to_file(_SVG, "png", cache_dir=cache, ttl_hours=24, scale=2.0)
    assert first == second
    assert first.is_file() and second.is_file()
    assert len(list(cache.glob("*.png"))) == 1


@requires_cairo
async def test_render_distinct_scale_is_a_distinct_file(tmp_path) -> None:
    cache = _cairo_dir(tmp_path)
    low = await render_svg_to_file(_SVG, "png", cache_dir=cache, ttl_hours=24, scale=1.0)
    high = await render_svg_to_file(_SVG, "png", cache_dir=cache, ttl_hours=24, scale=3.0)
    assert low != high
    assert len(list(cache.glob("*.png"))) == 2


# --- TTL sweep --------------------------------------------------------------


async def test_sweep_removes_stale_files_only(tmp_path) -> None:
    cache = _cairo_dir(tmp_path)
    cache.mkdir(parents=True)
    stale = cache / "stale.png"
    fresh = cache / "fresh.pdf"
    stale.write_bytes(b"\x89PNG\r\n\x1a\nxxxx")
    fresh.write_bytes(b"%PDF-1.4\nxxx")
    old = time.time() - 25 * 3600
    fresh_ts = time.time() - 2 * 3600
    os.utime(stale, (old, old))
    os.utime(fresh, (fresh_ts, fresh_ts))
    _sweep(cache, ttl_hours=24)
    assert not stale.exists()
    assert fresh.exists()


# --- HTTP endpoint ----------------------------------------------------------


async def _attachments_project(app, session, user):
    from app.services.attachments import get_or_create_attachments_project

    return await get_or_create_attachments_project(session, app.state.settings, user)


async def _attach_svg(app, owner, conversation_id: str) -> str:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await _attachments_project(app, session, user)
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(_SVG),
            "schema.svg",
            "image/svg+xml",
            None,
        )
        conv = await session.scalar(
            select(Conversation).where(Conversation.id == uuid.UUID(conversation_id))
        )
        assert conv is not None
        attachment = await attach_file(session, user, conv, row.id, app.state.settings)
        await session.commit()
        return str(attachment.id)


async def test_export_png_endpoint(app, owner, client) -> None:
    conversation = await create_conversation(client, owner["headers"])
    attachment_id = await _attach_svg(app, owner, conversation["id"])
    response = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/export?format=png",
        headers=owner["headers"],
    )
    if not _HAS_CAIRO:
        assert response.status_code in (200, 503)  # service renders or is unavailable
        return
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    disposition = response.headers.get("content-disposition", "")
    assert "attachment" in disposition
    assert "schema.png" in disposition


async def test_export_pdf_endpoint_returns_pdf(app, owner, client) -> None:
    """BUG-030: ?fmt=pdf must return real PDF bytes, not PNG saved as .pdf."""
    conversation = await create_conversation(client, owner["headers"])
    attachment_id = await _attach_svg(app, owner, conversation["id"])
    response = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/export?fmt=pdf",
        headers=owner["headers"],
    )
    if not _HAS_CAIRO:
        assert response.status_code in (200, 503)
        return
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")
    assert response.headers.get("content-type", "").startswith("application/pdf")
    assert "schema.pdf" in response.headers.get("content-disposition", "")


async def test_export_foreign_attachment_is_404(app, owner, client) -> None:
    second = await register_second_user(client)
    conversation = await create_conversation(client, owner["headers"])
    attachment_id = await _attach_svg(app, owner, conversation["id"])
    response = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/export?format=png",
        headers=second["headers"],
    )
    assert response.status_code == 404


async def test_export_non_svg_is_422(app, owner, client) -> None:
    conversation = await create_conversation(client, owner["headers"])
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        project = await _attachments_project(app, session, user)
        row = await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(b"plain"),
            "note.txt",
            "text/plain",
            None,
        )
        conv = await session.scalar(
            select(Conversation).where(Conversation.id == uuid.UUID(conversation["id"]))
        )
        assert conv is not None
        attachment = await attach_file(session, user, conv, row.id, app.state.settings)
        await session.commit()
        attachment_id = str(attachment.id)
    response = await client.get(
        f"/api/v1/conversations/{conversation['id']}/attachments/{attachment_id}/export?format=png",
        headers=owner["headers"],
    )
    assert response.status_code == 422
