from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text

# The product default provider is now `openai_compatible`, and an unconfigured
# deployment fails `validate_for_startup()` loudly. Tests keep using the mock
# provider end-to-end, so pin it in the environment BEFORE importing `app.main`
# (whose module-level `app = create_app()` runs startup validation).
os.environ.setdefault("SYNCHRO_AI_PROVIDER", "mock")

from app.core.config import Settings
from app.core.test_database import assert_test_database
from app.main import create_app
from app.models import Base

TEST_SECRET = "test-secret-at-least-32-characters-long"
PASSWORD = "correct-horse-battery-staple"


def _test_database_url() -> str:
    """PostgreSQL test URL, or "" for the default SQLite run.

    Fail-fast rules (refactoring plan, stage 1.1): a configured URL requires
    ``SYNCHRO_ENVIRONMENT=test`` and a database name ending in ``_test``; with
    ``SYNCHRO_REQUIRE_POSTGRES=1`` a missing URL is an error, not a silent skip.
    """
    url = os.environ.get("SYNCHRO_TEST_DATABASE_URL", "").strip()
    required = os.environ.get("SYNCHRO_REQUIRE_POSTGRES", "").strip() == "1"
    if not url:
        if required:
            raise RuntimeError("SYNCHRO_REQUIRE_POSTGRES=1 requires SYNCHRO_TEST_DATABASE_URL")
        return ""
    if os.environ.get("SYNCHRO_ENVIRONMENT", "").strip() != "test":
        raise RuntimeError("SYNCHRO_TEST_DATABASE_URL requires SYNCHRO_ENVIRONMENT=test")
    assert_test_database(url)
    return url


async def _require_migrated(application) -> None:
    """PostgreSQL tests never call ``create_all``: the schema must be at head."""
    try:
        async with application.state.db.engine.connect() as connection:
            version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception as exc:  # noqa: BLE001 - convert to a clear instruction
        raise RuntimeError(
            "PostgreSQL test database is not migrated: run `alembic upgrade head` "
            "against SYNCHRO_MIGRATION_DATABASE_URL first"
        ) from exc
    if not version:
        raise RuntimeError("PostgreSQL test database has no alembic_version row")


async def _truncate_all(application) -> None:
    """Reset data between PostgreSQL tests without touching alembic_version."""
    names = list(Base.metadata.tables.keys())
    if not names:
        return
    async with application.state.db.engine.begin() as connection:
        await connection.execute(
            text("TRUNCATE TABLE " + ", ".join(names) + " RESTART IDENTITY CASCADE")
        )


# Files in the PostgreSQL suite (refactoring plan, stage 1.1). Tagged here so the
# list lives in one place and the files themselves stay untouched. The SQLite run
# still executes them; `pytest -m postgres` selects them for the PG job.
POSTGRES_TEST_FILES = frozenset(
    {
        "test_migrations_postgres.py",
        "test_agent_journal.py",
        "test_agent_queue.py",
        "test_agent_runs.py",
        "test_agent_permissions.py",
        "test_agent_resume.py",
        "test_execution_review.py",
        "test_workspace.py",
        "test_workspace_bugs.py",
        "test_project_files_scenario.py",
        "test_project_workspace.py",
        "test_pending_tools.py",
        "test_tool_approval.py",
        "test_branches.py",
        "test_automations.py",
        "test_analytics.py",
        "test_quotas.py",
    }
)


# Migration tests that use a throwaway SQLite file even inside a marked module;
# they are not PostgreSQL tests and stay out of `-m postgres`.
SQLITE_ONLY_TESTS = frozenset(
    {
        "test_0017_branches_upgrade_head_on_clean_sqlite",
        "test_0022_user_quotas_upgrade_and_downgrade",
    }
)


def pytest_collection_modifyitems(config, items) -> None:  # noqa: ANN001 - pytest hook
    marker = pytest.mark.postgres
    for item in items:
        if item.path.name not in POSTGRES_TEST_FILES:
            continue
        if item.name.split("[")[0] in SQLITE_ONLY_TESTS:
            continue
        item.add_marker(marker)


@pytest.fixture
async def app(tmp_path) -> AsyncIterator:
    pg_url = _test_database_url()
    settings = Settings(
        environment="test",
        database_url=pg_url or f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        jwt_secret=TEST_SECRET,
        secrets_key=SecretStr(TEST_SECRET),
        allow_registration=True,
        ai_provider="mock",
        default_model="test-model",
        available_models="test-model,test-model-2",
        memory_auto_summary=False,
        memory_recent_messages=4,
        memory_summarize_after=2,
        # Isolate file storage per test so the suite never writes into the real
        # backend/workspace/ directory (code audit 2026-11-15).
        workspace_dir=str(tmp_path / "workspace"),
        bug_reports_dir=str(tmp_path / "bug_reports"),
        diagnostics_dir=str(tmp_path / "diagnostics"),
    )
    application = create_app(settings)
    if pg_url:
        await _require_migrated(application)
        await _truncate_all(application)
    else:
        await application.state.db.create_all()
    yield application
    from app.services.doc_embeddings import wait_for_scheduled_embeddings
    from app.services.workspace_extract import wait_for_scheduled_extractions

    await wait_for_scheduled_extractions()
    await wait_for_scheduled_embeddings()
    if pg_url:
        await _truncate_all(application)
    await application.state.db.dispose()


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest.fixture
async def owner(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": PASSWORD,
            "display_name": "Owner",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "tokens": body["tokens"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }


async def register_second_user(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "second@example.com", "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "headers": {"Authorization": f"Bearer {body['tokens']['access_token']}"},
    }
