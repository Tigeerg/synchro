"""CLI: prepare the project-workspace test project idempotently (A4).

Run from ``backend/``:

    python -m app.seed_workspace --email you@example.com

For a local SQLite stand the schema is created if missing; on PostgreSQL apply
migrations first (``alembic upgrade head``). A repeated run never duplicates the
project, plan or owner membership and never overwrites user edits.

``--password`` (with ``--email``) creates the owner account if it does not exist
yet — convenient for a fresh local stand.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import Database
from app.models.user import User
from app.services.project_workspace_seed import ensure_test_project

logger = logging.getLogger(__name__)


async def _ensure_user(session, settings, email: str | None, password: str | None):
    if email is None:
        return
    existing = await session.scalar(select(User).where(User.email == email))
    if existing is not None or not password:
        return
    from app.schemas.auth import RegisterRequest
    from app.services.auth import register_user

    await register_user(session, settings, RegisterRequest(email=email, password=password))
    logger.info("created local stand user %s", email)


async def _run(email: str | None, password: str | None) -> None:
    settings = get_settings()
    database = Database(settings)
    try:
        if settings.database_url.startswith("sqlite"):
            await database.create_all()
        async with database.session_factory() as session:
            await _ensure_user(session, settings, email, password)
            project = await ensure_test_project(session, email=email)
            print(f"project_id={project.id}")
            print(f"name={project.name}")
    finally:
        await database.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Seed the project-workspace test project.")
    parser.add_argument("--email", default=None, help="owner email (default: first user)")
    parser.add_argument(
        "--password",
        default=None,
        help="create the owner account with this password if it does not exist (local stand)",
    )
    args = parser.parse_args()
    asyncio.run(_run(args.email, args.password))


if __name__ == "__main__":
    main()
