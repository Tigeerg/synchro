"""Parser client and remote routing tests (stage 12b, H2a/H2b)."""

from __future__ import annotations

import base64
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services import document_runner, spreadsheet_runner, workspace_extract
from app.services.document_tools import DocumentTooLargeError, DocumentToolError
from app.services.parser_client import (
    PARSER_UNAVAILABLE_MESSAGE,
    ParserUnavailableError,
    call_parser,
)
from app.services.spreadsheet import SpreadsheetError, SpreadsheetTooLargeError
from app.services.worker_limits import reset_worker_stats
from app.services.workspace import resolve_file_path


def _settings(**overrides) -> Settings:
    base = {
        "environment": "test",
        "ai_provider": "mock",
        "extract_timeout": 30.0,
    }
    base.update(overrides)
    return Settings(**base)


@pytest.fixture(autouse=True)
def _reset_stats():
    reset_worker_stats()
    yield
    reset_worker_stats()


async def test_call_parser_posts_json_and_returns_response() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, json={"status": "ok"}, request=request)

    result = await call_parser(
        "/extract",
        {"filename": "a.txt"},
        _settings(parser_url="http://parser:8200/"),
        retry=True,
        transport=httpx.MockTransport(handler),
    )
    assert result == {"status": "ok"}
    assert seen["url"] == "http://parser:8200/extract"
    assert b"a.txt" in seen["body"]


async def test_call_parser_retries_read_once_on_503_and_timeout() -> None:
    calls = 0

    async def flaky(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"detail": "занят"}, request=request)
        return httpx.Response(200, json={"sheets": []}, request=request)

    result = await call_parser(
        "/sheet",
        {},
        _settings(parser_url="http://parser:8200"),
        retry=True,
        transport=httpx.MockTransport(flaky),
    )
    assert result == {"sheets": []}
    assert calls == 2

    timeout_calls = 0

    async def always_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("slow parser", request=request)

    with pytest.raises(ParserUnavailableError, match=PARSER_UNAVAILABLE_MESSAGE):
        await call_parser(
            "/document",
            {},
            _settings(parser_url="http://parser:8200"),
            retry=True,
            transport=httpx.MockTransport(always_timeout),
        )
    assert timeout_calls == 2


async def test_call_parser_does_not_retry_edits_or_client_errors() -> None:
    edit_calls = 0

    async def unavailable(request: httpx.Request) -> httpx.Response:
        nonlocal edit_calls
        edit_calls += 1
        return httpx.Response(503, json={"detail": "сервер занят"}, request=request)

    with pytest.raises(ParserUnavailableError, match="сервер занят") as exc_info:
        await call_parser(
            "/document",
            {"mode": "edit"},
            _settings(parser_url="http://parser:8200"),
            retry=False,
            transport=httpx.MockTransport(unavailable),
        )
    assert exc_info.value.status_code == 503
    assert edit_calls == 1

    bad_calls = 0

    async def too_large(request: httpx.Request) -> httpx.Response:
        nonlocal bad_calls
        bad_calls += 1
        return httpx.Response(413, json={"detail": "файл слишком большой"}, request=request)

    with pytest.raises(ParserUnavailableError, match="слишком большой") as large_info:
        await call_parser(
            "/sheet",
            {},
            _settings(parser_url="http://parser:8200"),
            retry=True,
            transport=httpx.MockTransport(too_large),
        )
    assert large_info.value.status_code == 413
    assert bad_calls == 1


async def test_spreadsheet_remote_routes_read_and_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(parser_url="http://parser:8200")
    path = tmp_path / "report.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    calls: list[tuple] = []

    async def fake_call(path_: str, payload: dict, cfg: Settings, *, retry: bool, transport=None):
        calls.append((path_, payload, retry))
        if payload.get("mode") == "edit":
            return {
                "summary": {"operations": 1},
                "data_base64": base64.b64encode(b"edited-bytes").decode("ascii"),
            }
        return {"format": "csv", "sheets": [{"name": "s1", "cells": []}], "truncated": False}

    def fail_local(*_args, **_kwargs):
        raise AssertionError("local spreadsheet worker must not run")

    monkeypatch.setattr(spreadsheet_runner, "call_parser", fake_call)
    monkeypatch.setattr(spreadsheet_runner, "run_parse_sheet", fail_local)
    monkeypatch.setattr(spreadsheet_runner, "run_edit_sheet", fail_local)

    parsed = await spreadsheet_runner.run_parse_sheet_async(path, "report.csv", settings)
    assert parsed["format"] == "csv"
    assert calls[0][0] == "/sheet"
    assert calls[0][2] is True
    assert calls[0][1]["filename"] == "report.csv"
    assert base64.b64decode(calls[0][1]["data_base64"]) == path.read_bytes()

    output, summary = await spreadsheet_runner.run_edit_sheet_async(
        path, "report.csv", [{"op": "set_cell", "cell": "A1", "value": "x"}], settings
    )
    assert output == b"edited-bytes"
    assert summary == {"operations": 1}
    assert calls[1][0] == "/spreadsheet"
    assert calls[1][2] is False
    assert calls[1][1]["mode"] == "edit"
    assert calls[1][1]["ops"][0]["value"] == "x"

    created, _ = await spreadsheet_runner.run_edit_sheet_async(
        None, None, [{"op": "set_cell", "cell": "A1", "value": "y"}], settings
    )
    assert created == b"edited-bytes"
    assert calls[2][1]["data_base64"] == ""


async def test_build_sheet_view_uses_parser_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(parser_url="http://parser:8200")
    path = tmp_path / "report.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    calls: list[tuple] = []

    async def fake_call(path_: str, payload: dict, cfg: Settings, *, retry: bool, transport=None):
        calls.append((path_, payload, retry))
        return {"format": "csv", "sheets": [{"name": "Sheet1", "cells": []}], "truncated": True}

    monkeypatch.setattr(spreadsheet_runner, "call_parser", fake_call)
    monkeypatch.setattr(spreadsheet_runner, "resolve_file_path", lambda *_args: path)
    monkeypatch.setattr(spreadsheet_runner, "run_parse_sheet", lambda *a, **k: {})
    row = SimpleNamespace(name="report.csv")
    view = await spreadsheet_runner.build_sheet_view(row, settings)
    assert view == {
        "filename": "report.csv",
        "format": "csv",
        "sheets": [{"name": "Sheet1", "cells": []}],
        "truncated": True,
    }
    assert len(calls) == 1
    assert calls[0][0] == "/sheet"
    assert calls[0][2] is True
    assert calls[0][1]["filename"] == "report.csv"


async def test_document_remote_routes_read_and_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(parser_url="http://parser:8200")
    path = tmp_path / "contract.docx"
    path.write_bytes(b"docx-source")
    calls: list[tuple] = []

    async def fake_call(path_: str, payload: dict, cfg: Settings, *, retry: bool, transport=None):
        calls.append((path_, payload, retry))
        if payload.get("mode") == "edit":
            return {
                "summary": {"replacements": 1},
                "data_base64": base64.b64encode(b"docx-edited").decode("ascii"),
            }
        return {"format": "docx", "paragraphs": [{"index": 0, "text": "Hello"}]}

    def fail_local(*_args, **_kwargs):
        raise AssertionError("local document worker must not run")

    monkeypatch.setattr(document_runner, "call_parser", fake_call)
    monkeypatch.setattr(document_runner, "run_read_document", fail_local)
    monkeypatch.setattr(document_runner, "run_edit_document", fail_local)

    parsed = await document_runner.run_read_document_async(
        path, "contract.docx", settings, start=1, limit=5, page=2
    )
    assert parsed["format"] == "docx"
    assert calls[0][0] == "/document"
    assert calls[0][2] is True
    assert calls[0][1]["mode"] == "read"
    assert calls[0][1]["start"] == 1
    assert calls[0][1]["limit"] == 5
    assert calls[0][1]["page"] == 2
    assert base64.b64decode(calls[0][1]["data_base64"]) == b"docx-source"

    output, summary = await document_runner.run_edit_document_async(
        path, "contract.docx", [{"op": "replace_text", "find": "a", "replace": "b"}], settings
    )
    assert output == b"docx-edited"
    assert summary == {"replacements": 1}
    assert calls[1][0] == "/document"
    assert calls[1][2] is False
    assert calls[1][1]["mode"] == "edit"
    assert calls[1][1]["filename"] == "contract.docx"


async def test_remote_error_mapping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "x.bin"
    path.write_bytes(b"x")
    settings = _settings(parser_url="http://parser:8200")

    async def unavailable(*_args, **_kwargs):
        raise ParserUnavailableError(PARSER_UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(spreadsheet_runner, "call_parser", unavailable)
    monkeypatch.setattr(document_runner, "call_parser", unavailable)

    async def expect_unavailable(coro) -> None:
        with pytest.raises(
            (spreadsheet_runner.SpreadsheetProcessError, document_runner.DocumentProcessError),
            match="недоступен",
        ):
            await coro

    await expect_unavailable(spreadsheet_runner.run_parse_sheet_async(path, "x.xlsx", settings))
    await expect_unavailable(spreadsheet_runner.run_edit_sheet_async(path, "x.xlsx", [], settings))
    await expect_unavailable(document_runner.run_read_document_async(path, "x.docx", settings))
    await expect_unavailable(document_runner.run_edit_document_async(path, "x.docx", [], settings))

    async def too_large(*_args, **_kwargs):
        raise ParserUnavailableError("файл слишком большой", status_code=413)

    monkeypatch.setattr(spreadsheet_runner, "call_parser", too_large)
    monkeypatch.setattr(document_runner, "call_parser", too_large)
    with pytest.raises(SpreadsheetTooLargeError, match="слишком большой"):
        await spreadsheet_runner.run_parse_sheet_async(path, "x.xlsx", settings)
    with pytest.raises(DocumentTooLargeError, match="слишком большой"):
        await document_runner.run_edit_document_async(path, "x.docx", [], settings)

    async def invalid(*_args, **_kwargs):
        raise ParserUnavailableError("битый файл", status_code=400)

    monkeypatch.setattr(spreadsheet_runner, "call_parser", invalid)
    monkeypatch.setattr(document_runner, "call_parser", invalid)
    with pytest.raises(SpreadsheetError, match="битый"):
        await spreadsheet_runner.run_parse_sheet_async(path, "x.xlsx", settings)
    with pytest.raises(DocumentToolError, match="битый"):
        await document_runner.run_read_document_async(path, "x.docx", settings)


async def test_empty_parser_url_uses_local_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(parser_url="")
    path = tmp_path / "local.bin"
    path.write_bytes(b"local")

    async def fail_remote(*_args, **_kwargs):
        raise AssertionError("parser must not be called without SYNCHRO_PARSER_URL")

    monkeypatch.setattr(spreadsheet_runner, "call_parser", fail_remote)
    monkeypatch.setattr(document_runner, "call_parser", fail_remote)
    monkeypatch.setattr(
        spreadsheet_runner,
        "run_parse_sheet",
        lambda *_a, **_k: {"format": "csv", "sheets": []},
    )
    monkeypatch.setattr(
        spreadsheet_runner,
        "run_edit_sheet",
        lambda *_a, **_k: (b"local-xlsx", {"operations": 1}),
    )
    monkeypatch.setattr(
        document_runner,
        "run_read_document",
        lambda *_a, **_k: {"format": "docx", "paragraphs": []},
    )
    monkeypatch.setattr(
        document_runner,
        "run_edit_document",
        lambda *_a, **_k: (b"local-docx", {"replacements": 1}),
    )

    assert (await spreadsheet_runner.run_parse_sheet_async(path, "x.csv", settings))[
        "format"
    ] == "csv"
    assert await spreadsheet_runner.run_edit_sheet_async(path, "x.xlsx", [], settings) == (
        b"local-xlsx",
        {"operations": 1},
    )
    assert (await document_runner.run_read_document_async(path, "x.docx", settings))[
        "format"
    ] == "docx"
    assert await document_runner.run_edit_document_async(path, "x.docx", [], settings) == (
        b"local-docx",
        {"replacements": 1},
    )


async def test_extraction_routes_through_parser_and_records_failure(
    app, owner: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Parser")
        session.add(project)
        await session.flush()
        file_row = WorkspaceFile(
            user_id=user.id,
            project_id=project.id,
            path="note.txt",
            name="note.txt",
            mime="text/plain",
            size_bytes=5,
            sha256="0" * 64,
            storage_key="k",
        )
        session.add(file_row)
        await session.commit()
        user_id = user.id
        project_id = project.id
        file_id = file_row.id

    settings = app.state.settings
    disk_path = resolve_file_path(settings, file_row)
    disk_path.parent.mkdir(parents=True, exist_ok=True)
    disk_path.write_bytes(b"hello")
    old_url = settings.parser_url
    settings.parser_url = "http://parser:8200"
    calls: list[tuple] = []

    async def fake_call(path_: str, payload: dict, cfg: Settings, *, retry: bool, transport=None):
        calls.append((path_, payload, retry))
        return {
            "status": "ready",
            "error": None,
            "text": "hello from parser",
            "meta": {"chars": 17},
        }

    try:
        monkeypatch.setattr(workspace_extract, "call_parser", fake_call)
        status = await workspace_extract._process_extraction(
            app.state.db, settings, user_id, project_id, file_id
        )
        assert status == "ready"
        assert calls[0][0] == "/extract"
        assert calls[0][2] is True
        assert calls[0][1]["filename"] == "note.txt"
        assert base64.b64decode(calls[0][1]["data_base64"]) == b"hello"
        assert calls[0][1]["max_chars"] == settings.extract_max_chars
        async with app.state.db.session_factory() as session:
            row = await session.get(WorkspaceFile, file_id)
            assert row is not None
            assert row.extracted_text == "hello from parser"
            row.extract_status = "failed"
            await session.commit()

        async def unavailable(*_args, **_kwargs):
            raise ParserUnavailableError(PARSER_UNAVAILABLE_MESSAGE)

        monkeypatch.setattr(workspace_extract, "call_parser", unavailable)
        status = await workspace_extract._process_extraction(
            app.state.db, settings, user_id, project_id, file_id
        )
        assert status == "failed"
        async with app.state.db.session_factory() as session:
            row = await session.get(WorkspaceFile, file_id)
            assert row is not None
            assert row.extract_status == "failed"
            assert PARSER_UNAVAILABLE_MESSAGE in (row.extract_error or "")
    finally:
        settings.parser_url = old_url
