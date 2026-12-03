from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()

# Test-only migration target (refactoring plan, stage 1.1). A test database URL
# is accepted only in the test environment and only when its name ends in
# `_test`; otherwise migration refuses to run instead of falling back to the
# product database.
_database_url = settings.database_url
_migration_url = os.environ.get("SYNCHRO_MIGRATION_DATABASE_URL", "").strip()
if _migration_url:
    if os.environ.get("SYNCHRO_ENVIRONMENT", "").strip() != "test":
        raise RuntimeError(
            "SYNCHRO_MIGRATION_DATABASE_URL is only allowed with SYNCHRO_ENVIRONMENT=test"
        )
    from app.core.test_database import assert_test_database

    assert_test_database(_migration_url)
    _database_url = _migration_url
config.set_main_option("sqlalchemy.url", _database_url)
target_metadata = Base.metadata


def _include_object(object_, name, type_, reflected, compare_to):  # noqa: ANN001
    """Keep autogenerate from touching DB-only objects.

    ``messages.content_tsv`` is a PostgreSQL generated tsvector column created by
    migration 0066; it is intentionally not mapped on the ORM model (SQLite
    tests cannot create it), so autogenerate must ignore it and its GIN index.
    """
    if type_ == "column" and name == "content_tsv":
        return False
    if type_ == "index" and name == "ix_messages_content_tsv":
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_include_object,
        render_as_batch=_database_url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=_include_object,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
