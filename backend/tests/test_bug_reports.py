from __future__ import annotations

import io
import json
import os
from pathlib import Path

import httpx
from PIL import Image

from tests.conftest import register_second_user


def _png_bytes(color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, format="PNG")
    return buffer.getvalue()


async def test_bug_report_lifecycle(client: httpx.AsyncClient, owner: dict, app) -> None:
    created = await client.post(
        "/api/v1/bug-reports",
        json={
            "title": "Вложение зависает",
            "description": "При отправке сообщения с вложением всё зависает.",
            "steps": "1. Открыть чат\n2. Прикрепить файл\n3. Отправить",
            "expected": "Сообщение отправляется",
            "actual": "Вечная загрузка",
            "severity": "high",
            "context": {"app_version": "1.0.1", "url": "/c/1", "last_request_id": "abc"},
            "include_logs": False,
        },
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["public_id"].startswith("BR-")
    assert body["status"] == "new"
    assert body["severity"] == "high"
    report_id = body["id"]

    # Artifacts are written outside git (report.md + context.json).
    directory = Path(app.state.settings.bug_reports_dir)
    report_md = directory / body["public_id"] / "report.md"
    markdown = report_md.read_text(encoding="utf-8")
    assert body["public_id"] in markdown
    assert "Вложение зависает" in markdown
    context = json.loads((directory / body["public_id"] / "context.json").read_text("utf-8"))
    assert context["last_request_id"] == "abc"

    listed = await client.get("/api/v1/bug-reports", headers=owner["headers"])
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    fetched = await client.get(f"/api/v1/bug-reports/{report_id}", headers=owner["headers"])
    assert fetched.status_code == 200

    other = await register_second_user(client)
    forbidden = await client.get(f"/api/v1/bug-reports/{report_id}", headers=other["headers"])
    assert forbidden.status_code == 404

    # Owner-only admin list / patch / export.
    admin_other = await client.get("/api/v1/admin/bug-reports", headers=other["headers"])
    assert admin_other.status_code == 403
    admin = await client.get("/api/v1/admin/bug-reports", headers=owner["headers"])
    assert admin.status_code == 200
    assert admin.json()["total"] == 1

    patched = await client.patch(
        f"/api/v1/admin/bug-reports/{report_id}",
        json={"status": "triaged"},
        headers=owner["headers"],
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "triaged"

    export = await client.get("/api/v1/admin/bug-reports/export", headers=owner["headers"])
    assert export.status_code == 200
    assert export.headers["content-type"] == "application/zip"
    assert export.content[:2] == b"PK"

    removed = await client.delete(f"/api/v1/bug-reports/{report_id}", headers=owner["headers"])
    assert removed.status_code == 204
    gone = await client.get(f"/api/v1/bug-reports/{report_id}", headers=owner["headers"])
    assert gone.status_code == 404


async def test_bug_report_screenshot_upload(client: httpx.AsyncClient, owner: dict, app) -> None:
    created = await client.post(
        "/api/v1/bug-reports",
        json={"title": "Скрин", "description": "Ошибка на экране"},
        headers=owner["headers"],
    )
    assert created.status_code == 201
    report_id = created.json()["id"]

    upload = await client.post(
        f"/api/v1/bug-reports/{report_id}/files",
        files={"file": ("shot.png", _png_bytes(), "image/png")},
        headers=owner["headers"],
    )
    assert upload.status_code == 201, upload.text

    directory = Path(app.state.settings.bug_reports_dir)
    screenshots = directory / created.json()["public_id"] / "screenshots"
    files = os.listdir(screenshots)
    assert len(files) == 1
    assert files[0].endswith(".png")

    # Documents are accepted too (BR-2026-0001): a .txt is stored under files/.
    doc = await client.post(
        f"/api/v1/bug-reports/{report_id}/files",
        files={"file": ("note.txt", b"hello", "text/plain")},
        headers=owner["headers"],
    )
    assert doc.status_code == 201, doc.text
    doc_files = os.listdir(directory / created.json()["public_id"] / "files")
    assert len(doc_files) == 1
    assert doc_files[0].endswith(".txt")

    # A truly unsupported type is still rejected.
    bad = await client.post(
        f"/api/v1/bug-reports/{report_id}/files",
        files={"file": ("evil.exe", b"MZ", "application/x-msdownload")},
        headers=owner["headers"],
    )
    assert bad.status_code == 422
