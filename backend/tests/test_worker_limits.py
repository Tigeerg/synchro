"""Shared parser worker limiter, stats and memory limits (H1/H4)."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import types
import uuid
from pathlib import Path

import pytest

from app.core.config import Settings
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.worker_limits import (
    BUSY_MESSAGE,
    WorkerBusyError,
    get_worker_stats,
    reset_worker_stats,
    run_worker,
    worker_slot,
)


def _settings(**overrides) -> Settings:
    base = {
        "environment": "test",
        "ai_provider": "mock",
        "parser_max_concurrency": 2,
        "parser_queue_timeout_seconds": 5.0,
        "parser_mem_limit": 768 * 1024 * 1024,
    }
    base.update(overrides)
    return Settings(**base)


@pytest.fixture(autouse=True)
def _reset_stats():
    reset_worker_stats()
    yield
    reset_worker_stats()


async def test_worker_slot_bounds_concurrency_for_six_tasks() -> None:
    settings = _settings()
    state = {"active": 0, "max": 0, "finished": 0}
    lock = threading.Lock()

    def work(index: int) -> dict:
        with lock:
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
        time.sleep(0.04)
        with lock:
            state["active"] -= 1
            state["finished"] += 1
        return {"status": "ok", "index": index}

    results = await asyncio.gather(
        *(run_worker(settings, kind="spreadsheet", fn=work, index=i) for i in range(6))
    )

    assert [item["index"] for item in results] == list(range(6))
    assert state["finished"] == 6
    assert state["max"] <= 2
    stats = get_worker_stats(settings)
    assert stats["limit"] == 2
    assert stats["peak_active"] == 2
    assert stats["active"] == 0
    assert stats["waiting"] == 0
    assert stats["total"] == 6
    assert stats["failed"] == 0


async def test_worker_slot_rejects_when_queue_timeout_expires(caplog) -> None:
    settings = _settings(parser_max_concurrency=1)
    settings.parser_queue_timeout_seconds = 0.05
    entered = asyncio.Event()
    release = asyncio.Event()

    async def holder() -> None:
        async with worker_slot(settings, kind="extract"):
            entered.set()
            await release.wait()

    task = asyncio.create_task(holder())
    await entered.wait()

    async def try_enter() -> None:
        async with worker_slot(settings, kind="spreadsheet"):
            pass

    with caplog.at_level(logging.WARNING, logger="app.services.worker_limits"):
        with pytest.raises(WorkerBusyError, match=BUSY_MESSAGE):
            await try_enter()

    stats = get_worker_stats(settings)
    assert stats["active"] == 1
    assert stats["waiting"] == 0
    assert stats["peak_active"] == 1
    assert stats["rejected"] == 1
    records = [r for r in caplog.records if r.getMessage() == "parser_worker_busy"]
    assert records and records[-1].kind == "spreadsheet"
    assert "path" not in records[-1].__dict__

    release.set()
    await task
    stats = get_worker_stats(settings)
    assert stats["active"] == 0
    assert stats["waiting"] == 0


async def test_run_worker_counts_failures_and_logs_done(caplog) -> None:
    settings = _settings()

    def boom() -> None:
        raise RuntimeError("worker exploded")

    def failed_status() -> dict:
        return {"status": "failed"}

    with caplog.at_level(logging.INFO, logger="app.services.worker_limits"):
        with pytest.raises(RuntimeError, match="worker exploded"):
            await run_worker(settings, kind="document", fn=boom)
        result = await run_worker(settings, kind="document", fn=failed_status)

    assert result == {"status": "failed"}
    stats = get_worker_stats(settings)
    assert stats["total"] == 2
    assert stats["failed"] == 2
    assert stats["active"] == 0
    records = [r for r in caplog.records if r.getMessage() == "parser_worker_done"]
    assert len(records) >= 2
    assert all(hasattr(record, "duration_ms") for record in records)
    assert any(record.ok is False and record.kind == "document" for record in records)

    reset_worker_stats()
    assert get_worker_stats(settings) == {
        "limit": 2,
        "memory_limit_mb": 768,
        "queue_timeout_seconds": 5.0,
        "active": 0,
        "waiting": 0,
        "peak_active": 0,
        "peak_waiting": 0,
        "total": 0,
        "rejected": 0,
        "failed": 0,
    }


def test_get_worker_stats_reports_configured_limits() -> None:
    settings = _settings(
        parser_max_concurrency=4,
        parser_queue_timeout_seconds=12.5,
        parser_mem_limit=512 * 1024 * 1024,
    )
    stats = get_worker_stats(settings)
    assert stats["limit"] == 4
    assert stats["memory_limit_mb"] == 512
    assert stats["queue_timeout_seconds"] == 12.5
    for key in (
        "active",
        "waiting",
        "peak_active",
        "peak_waiting",
        "total",
        "rejected",
        "failed",
    ):
        assert stats[key] == 0


def test_posix_preexec_uses_parser_mem_limit_and_keeps_extract_default(monkeypatch) -> None:
    from app.services.workspace_extract import _posix_preexec

    calls: list[tuple[int, tuple[int, int]]] = []
    fake = types.ModuleType("resource")
    fake.RLIMIT_CPU = 0
    fake.RLIMIT_AS = 1
    fake.RLIMIT_FSIZE = 2
    fake.setrlimit = lambda resource_id, limits: calls.append((resource_id, limits))
    monkeypatch.setitem(sys.modules, "resource", fake)

    settings = Settings(
        environment="test",
        extract_mem_limit=2 * 1024 * 1024 * 1024,
        parser_mem_limit=768 * 1024 * 1024,
        extract_timeout=30.0,
        extract_fsize_limit=1000,
    )
    _posix_preexec(settings, settings.parser_mem_limit)()
    assert (fake.RLIMIT_AS, (settings.parser_mem_limit, settings.parser_mem_limit)) in calls

    calls.clear()
    _posix_preexec(settings)()
    assert (fake.RLIMIT_AS, (settings.extract_mem_limit, settings.extract_mem_limit)) in calls


async def test_process_extraction_busy_marks_failed_and_can_be_retried(
    app, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import workspace_extract

    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="P")
        session.add(project)
        await session.flush()
        file_row = WorkspaceFile(
            user_id=user.id,
            project_id=project.id,
            path="note.txt",
            name="note.txt",
            mime="text/plain",
            size_bytes=4,
            sha256="0" * 64,
            storage_key="k",
        )
        session.add(file_row)
        await session.commit()
        user_id = user.id
        project_id = project.id
        file_id = file_row.id

    async def busy_worker(*args, **kwargs):
        raise WorkerBusyError(BUSY_MESSAGE)

    monkeypatch.setattr(workspace_extract, "run_worker", busy_worker)
    status = await workspace_extract._process_extraction(
        app.state.db, app.state.settings, user_id, project_id, file_id
    )
    assert status == "failed"
    async with app.state.db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        assert row is not None
        assert row.extract_status == "failed"
        assert row.extract_error == BUSY_MESSAGE
        assert row.extracted_at is not None


async def test_spreadsheet_and_document_wrappers_map_busy_to_process_errors(monkeypatch) -> None:
    from app.services import document_runner, spreadsheet_runner

    async def busy_worker(*args, **kwargs):
        raise WorkerBusyError(BUSY_MESSAGE)

    monkeypatch.setattr(spreadsheet_runner, "run_worker", busy_worker)
    monkeypatch.setattr(document_runner, "run_worker", busy_worker)
    settings = _settings()

    with pytest.raises(spreadsheet_runner.SpreadsheetProcessError, match=BUSY_MESSAGE):
        await spreadsheet_runner.run_parse_sheet_async(Path("x.xlsx"), "x.xlsx", settings)
    with pytest.raises(spreadsheet_runner.SpreadsheetProcessError, match=BUSY_MESSAGE):
        await spreadsheet_runner.run_edit_sheet_async(None, None, [], settings)
    with pytest.raises(document_runner.DocumentProcessError, match=BUSY_MESSAGE):
        await document_runner.run_read_document_async(Path("x.docx"), "x.docx", settings)
    with pytest.raises(document_runner.DocumentProcessError, match=BUSY_MESSAGE):
        await document_runner.run_edit_document_async(Path("x.docx"), "x.docx", [], settings)
