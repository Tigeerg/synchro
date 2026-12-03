"""PostgreSQL migration round-trip (refactoring plan, stage 1.1).

Runs only with ``SYNCHRO_TEST_DATABASE_URL`` pointing at a ``*_test`` database;
skips otherwise, and fails when ``SYNCHRO_REQUIRE_POSTGRES=1`` demands a run.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _test_url() -> str:
    url = os.environ.get("SYNCHRO_TEST_DATABASE_URL", "").strip()
    required = os.environ.get("SYNCHRO_REQUIRE_POSTGRES", "").strip() == "1"
    if not url:
        if required:
            raise RuntimeError("SYNCHRO_REQUIRE_POSTGRES=1 requires SYNCHRO_TEST_DATABASE_URL")
        pytest.skip("SYNCHRO_TEST_DATABASE_URL is not set")
    if os.environ.get("SYNCHRO_ENVIRONMENT", "").strip() != "test":
        raise RuntimeError("SYNCHRO_TEST_DATABASE_URL requires SYNCHRO_ENVIRONMENT=test")
    from app.core.test_database import assert_test_database

    assert_test_database(url)
    return url


async def _public_tables(url: str) -> set[str]:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return set(rows.scalars().all())
    finally:
        await engine.dispose()


def test_migrations_upgrade_and_downgrade_on_postgres() -> None:
    url = _test_url()
    os.environ["SYNCHRO_MIGRATION_DATABASE_URL"] = url

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))

    command.downgrade(config, "base")
    assert not (
        {"agent_runs", "agent_tool_calls", "pending_tools", "messages"}
        & asyncio.run(_public_tables(url))
    )

    command.upgrade(config, "head")
    tables = asyncio.run(_public_tables(url))
    assert {
        "users",
        "conversations",
        "messages",
        "pending_tools",
        "agent_runs",
        "agent_steps",
        "agent_tool_calls",
        "agent_tool_results",
    } <= tables

    # Downgrading back to base must remove the additive journal tables again.
    command.downgrade(config, "base")
    assert "agent_runs" not in asyncio.run(_public_tables(url))

    # Leave the database migrated for the other PostgreSQL tests.
    command.upgrade(config, "head")
