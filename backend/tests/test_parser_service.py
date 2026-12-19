"""Isolated parser service endpoints (stage 12b, H2a/H2b)."""

from __future__ import annotations

import base64
import io
import tempfile
from pathlib import Path

import anyio
import httpx
import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from app.services import parser_service
from app.services.parser_service import PARSER_MAX_INPUT_BYTES
from app.services.parser_service import app as parser_app


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet["A1"] = "Name"
    sheet["B1"] = "Value"
    sheet["A2"] = "Alice"
    sheet["B2"] = 41
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _docx_bytes(text: str = "Hello parser") -> bytes:
    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.fixture
async def parser_client():
    transport = httpx.ASGITransport(app=parser_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://parser") as client:
        yield client


async def test_health(parser_client: httpx.AsyncClient) -> None:
    response = await parser_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_extract_text_returns_ready(parser_client: httpx.AsyncClient) -> None:
    response = await parser_client.post(
        "/extract",
        json={
            "filename": "note.txt",
            "data_base64": _b64(b"hello from parser"),
            "max_chars": 100,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["error"] is None
    assert "hello from parser" in body["text"]
    assert body["meta"]["chars"] == len("hello from parser")


async def test_sheet_csv_returns_structure(parser_client: httpx.AsyncClient) -> None:
    csv = b"name,value\nAlice,42\n"
    response = await parser_client.post(
        "/sheet",
        json={"filename": "report.csv", "data_base64": _b64(csv)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["format"] == "csv"
    sheet = body["sheets"][0]
    cells = {cell["address"]: cell["value"] for cell in sheet["cells"]}
    assert cells["A1"] == "name"
    assert cells["B1"] == "value"
    assert cells["A2"] == "Alice"
    assert cells["B2"] == "42"


async def test_spreadsheet_read_and_edit_xlsx(parser_client: httpx.AsyncClient) -> None:
    source = _xlsx_bytes()
    read = await parser_client.post(
        "/spreadsheet",
        json={
            "mode": "read",
            "filename": "report.xlsx",
            "data_base64": _b64(source),
        },
    )
    assert read.status_code == 200, read.text
    sheet = read.json()["sheets"][0]
    assert sheet["name"] == "Data"
    cells = {cell["address"]: cell["value"] for cell in sheet["cells"]}
    assert cells["A2"] == "Alice"
    assert cells["B2"] == 41

    edit = await parser_client.post(
        "/spreadsheet",
        json={
            "mode": "edit",
            "filename": "report.xlsx",
            "data_base64": _b64(source),
            "ops": [{"op": "set_cell", "cell": "B2", "value": 99}],
        },
    )
    assert edit.status_code == 200, edit.text
    body = edit.json()
    assert body["summary"]["operations"] == 1
    output = base64.b64decode(body["data_base64"])
    workbook = load_workbook(io.BytesIO(output))
    assert workbook.active["B2"].value == 99
    workbook.close()

    created = await parser_client.post(
        "/spreadsheet",
        json={
            "mode": "edit",
            "filename": "new.xlsx",
            "data_base64": "",
            "ops": [{"op": "set_cell", "cell": "A1", "value": "fresh"}],
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["summary"]["operations"] == 1


async def test_document_read_and_edit_docx(parser_client: httpx.AsyncClient) -> None:
    source = _docx_bytes("Hello parser")
    read = await parser_client.post(
        "/document",
        json={
            "mode": "read",
            "filename": "contract.docx",
            "data_base64": _b64(source),
        },
    )
    assert read.status_code == 200, read.text
    parsed = read.json()
    assert parsed["format"] == "docx"
    assert parsed["paragraphs"][0]["text"] == "Hello parser"

    edit = await parser_client.post(
        "/document",
        json={
            "mode": "edit",
            "filename": "contract.docx",
            "data_base64": _b64(source),
            "ops": [{"op": "replace_text", "find": "Hello", "replace": "Hi"}],
        },
    )
    assert edit.status_code == 200, edit.text
    body = edit.json()
    assert body["summary"]["replacements"] == 1
    output = base64.b64decode(body["data_base64"])
    document = Document(io.BytesIO(output))
    assert document.paragraphs[0].text == "Hi parser"


async def test_invalid_base64_and_oversized_payload(
    parser_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert PARSER_MAX_INPUT_BYTES == 25 * 1024 * 1024
    invalid = await parser_client.post(
        "/sheet",
        json={"filename": "bad.csv", "data_base64": "not base64!!"},
    )
    assert invalid.status_code == 400
    assert "base64" in invalid.json()["detail"]
    assert "Traceback" not in invalid.text

    monkeypatch.setattr(parser_service, "PARSER_MAX_INPUT_BYTES", 8)
    too_large = await parser_client.post(
        "/extract",
        json={"filename": "big.txt", "data_base64": _b64(b"0123456789")},
    )
    assert too_large.status_code == 413
    assert "большой" in too_large.json()["detail"]
    assert "Traceback" not in too_large.text


async def test_bad_mode_and_garbage_files_return_safe_errors(
    parser_client: httpx.AsyncClient,
) -> None:
    bad_sheet_mode = await parser_client.post(
        "/spreadsheet",
        json={"mode": "delete", "filename": "x.xlsx", "data_base64": ""},
    )
    assert bad_sheet_mode.status_code == 400
    bad_doc_mode = await parser_client.post(
        "/document",
        json={"mode": "delete", "filename": "x.docx", "data_base64": ""},
    )
    assert bad_doc_mode.status_code == 400

    garbage = _b64(b"this is not a real office file")
    bad_sheet = await parser_client.post(
        "/sheet",
        json={"filename": "broken.xlsx", "data_base64": garbage},
    )
    assert bad_sheet.status_code == 400
    assert "Traceback" not in bad_sheet.text

    bad_doc = await parser_client.post(
        "/document",
        json={"mode": "read", "filename": "broken.docx", "data_base64": garbage},
    )
    assert bad_doc.status_code == 400
    assert "Traceback" not in bad_doc.text

    bad_extract = await parser_client.post(
        "/extract",
        json={"filename": "broken.docx", "data_base64": garbage},
    )
    assert bad_extract.status_code == 200
    assert bad_extract.json()["status"] == "failed"
    assert "Traceback" not in bad_extract.text


async def test_temp_files_are_removed(
    parser_client: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    response = await parser_client.post(
        "/sheet",
        json={"filename": "report.csv", "data_base64": _b64(b"a,b\n1,2\n")},
    )
    assert response.status_code == 200, response.text
    extract = await parser_client.post(
        "/extract",
        json={"filename": "note.txt", "data_base64": _b64(b"cleanup me")},
    )
    assert extract.status_code == 200, extract.text
    remaining = await anyio.to_thread.run_sync(lambda: list(tmp_path.iterdir()))
    assert remaining == []
