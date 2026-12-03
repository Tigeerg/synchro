"""Test-only guard against running tests or migrations against a real database.

Both the pytest fixture and ``alembic/env.py`` call :func:`assert_test_database`
before touching a database from ``SYNCHRO_TEST_DATABASE_URL`` /
``SYNCHRO_MIGRATION_DATABASE_URL``. Any URL whose database name does not end in
``_test`` is refused with a hard error; there is no fallback to the product URL.

Kept in ``app.core`` (not ``tests``) so the Alembic environment can import it
without depending on the test package.
"""

from __future__ import annotations

from sqlalchemy.engine import make_url


def test_database_name(url: str) -> str:
    return make_url(url).database or ""


def assert_test_database(url: str) -> str:
    """Return the database name or raise when it is not an obvious test database."""
    if not url or not url.strip():
        raise RuntimeError("test database URL is empty")
    name = test_database_name(url)
    if not name:
        raise RuntimeError("test database URL has no database name")
    if not name.endswith("_test"):
        raise RuntimeError(f"refusing to use database '{name}': the name must end with '_test'")
    if make_url(url).get_backend_name() not in {"postgresql"}:
        raise RuntimeError("the test database must be PostgreSQL (postgresql+asyncpg)")
    return name
