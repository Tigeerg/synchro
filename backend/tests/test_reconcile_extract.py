from __future__ import annotations

import subprocess
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.models.workspace import WorkspaceFile
from app.schemas.attachment import normalize_extract_status
from app.services.workspace_extract import reconcile_stuck_extractions, run_reconcile_guarded
from tests.test_projects import create_project

# Reconcile treats anything older than extract_timeout (30 s) + grace (60 s) as
# orphaned; use well beyond that.
_AGE = 200


@pytest.fixture
async def ws(app, tmp_path) -> str:
    workspace_dir = tmp_path / "workspace"
    app.state.settings.workspace_dir = str(workspace_dir)
    return str(workspace_dir)


async def _set_stuck(
    db,
    file_id,
    *,
    extract_status: str | None = None,
    summary_status: str | None = None,
    age: int = _AGE,
) -> None:
    """Force a file into a stuck state with an old timestamp via core UPDATE.

    Uses a core update (not ORM) so ``updated_at``'s onupdate expression does not
    overwrite our backdated value.
    """
    values: dict = {"updated_at": datetime.now(UTC) - timedelta(seconds=age)}
    if extract_status is not None:
        values["extract_status"] = extract_status
    if summary_status is not None:
        values["summary_status"] = summary_status
        values["summary_updated_at"] = datetime.now(UTC) - timedelta(seconds=age)
    async with db.session_factory() as session:
        await session.execute(
            update(WorkspaceFile).where(WorkspaceFile.id == uuid.UUID(file_id)).values(**values)
        )
        await session.commit()


async def _upload(
    client: httpx.AsyncClient, headers: dict, project_id: str, name: str, data: bytes
) -> dict:
    files = {"file": (name, data, "application/octet-stream")}
    response = await client.post(
        f"/api/v1/projects/{project_id}/files", files=files, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _file_row(db, file_id) -> WorkspaceFile:
    async with db.session_factory() as session:
        return await session.scalar(
            select(WorkspaceFile).where(WorkspaceFile.id == uuid.UUID(file_id))
        )


async def test_reconcile_stuck_extract_becomes_ready(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"some plain text")
    await _set_stuck(app.state.db, row["id"], extract_status="pending")

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.claimed == 1
    assert result.extract_ready == 1

    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "ready"
    assert db_row.extracted_text is not None


async def test_reconcile_stuck_summary_becomes_ready(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"mail bob@corp.io")
    # Extract is already ready; only the summary is stuck in pending.
    await _set_stuck(app.state.db, row["id"], summary_status="pending")

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.claimed == 1
    # The stuck "pending" summary must be moved to a terminal state. With the
    # mock provider (no usable key) the outcome is "skipped"; with a real
    # provider it would be "ready"/"failed" — in no case may it stay "pending".
    assert result.summary_ready + result.summary_failed <= 1

    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "ready"
    assert db_row.summary_status in {"ready", "failed", "skipped"}
    assert db_row.summary_status != "pending"


async def test_fresh_pending_not_reconciled(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    """A recently uploaded file within the grace window is left alone (its own
    background task may still be running)."""
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"recent")
    await _set_stuck(app.state.db, row["id"], extract_status="pending", age=5)

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.claimed == 0
    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "pending"


async def test_atomic_claim_skips_fresh_claimed_file(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    """A live extraction (fresh ``extracting``) must not be double-processed by
    reconciliation: the DB-level guard stays intact within the grace window."""
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"claimed")
    await _set_stuck(app.state.db, row["id"], extract_status="extracting", age=5)

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.claimed == 0
    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "extracting"


async def test_stale_extracting_file_is_reclaimed(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    """An ``extracting`` row left behind by a crashed/lost background task is
    reclaimed after the grace window instead of staying stuck forever."""
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"reclaim")
    await _set_stuck(app.state.db, row["id"], extract_status="extracting")

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.claimed == 1
    assert result.extract_ready == 1
    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "ready"


async def test_reconcile_idempotent_double_run(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"twice")
    await _set_stuck(app.state.db, row["id"], extract_status="pending")

    first = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert first.claimed == 1
    # Second run: nothing is pending any more, no corruption.
    second = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert second.claimed == 0

    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "ready"
    assert db_row.extract_error is None


async def test_reconcile_failed_extraction_sets_reason(
    client: httpx.AsyncClient, owner: dict, app, ws: str, monkeypatch
) -> None:
    def _timeout(*_args, **_kwargs) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired("cmd", 1)

    monkeypatch.setattr("app.services.workspace_extract.subprocess.run", _timeout)
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"boom")
    await _set_stuck(app.state.db, row["id"], extract_status="pending")

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings)
    assert result.extract_failed == 1

    db_row = await _file_row(app.state.db, row["id"])
    assert db_row.extract_status == "failed"
    assert db_row.extract_error is not None
    assert "timed out" in db_row.extract_error


async def test_manual_retry_clears_failed(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    """POST /extract must retry a previously failed file (BUG-019 req: retry)."""
    project = await create_project(client, owner["headers"])
    row = await _upload(client, owner["headers"], project["id"], "note.txt", b"retry me")
    await _set_stuck(app.state.db, row["id"], extract_status="failed")
    async with app.state.db.session_factory() as session:
        await session.execute(
            update(WorkspaceFile)
            .where(WorkspaceFile.id == uuid.UUID(row["id"]))
            .values(extract_error="previous boom")
        )
        await session.commit()

    trigger = await client.post(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/extract", headers=owner["headers"]
    )
    assert trigger.status_code == 202, trigger.text

    text = await client.get(
        f"/api/v1/projects/{project['id']}/files/{row['id']}/text", headers=owner["headers"]
    )
    assert text.status_code == 200
    assert text.json()["status"] == "ready"


async def test_reconcile_guard_swallows_errors(
    client: httpx.AsyncClient, owner: dict, app, ws: str, monkeypatch
) -> None:
    async def _boom(*_args, **_kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr("app.services.workspace_extract.reconcile_stuck_extractions", _boom)
    # Must not raise even though the underlying reconcile explodes.
    await run_reconcile_guarded(app.state.db, app.state.settings, reason="test")


async def test_reconcile_limit_bounds_parallelism(
    client: httpx.AsyncClient, owner: dict, app, ws: str
) -> None:
    project = await create_project(client, owner["headers"])
    ids = []
    for i in range(4):
        row = await _upload(client, owner["headers"], project["id"], f"f{i}.txt", b"x")
        await _set_stuck(app.state.db, row["id"], extract_status="pending")
        ids.append(row["id"])

    result = await reconcile_stuck_extractions(app.state.db, app.state.settings, limit=2)
    assert result.claimed == 2
    # Remaining two are still pending (not processed in this bounded pass).
    await reconcile_stuck_extractions(app.state.db, app.state.settings, limit=2)
    for file_id in ids:
        db_row = await _file_row(app.state.db, file_id)
        assert db_row.extract_status == "ready"


def test_normalize_extracting_maps_to_pending() -> None:
    assert normalize_extract_status("extracting") == "pending"
    assert normalize_extract_status("ready") == "ready"
    assert normalize_extract_status("failed") == "failed"
    assert normalize_extract_status("unsupported") == "none"
