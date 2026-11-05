from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic.config import Config

from alembic import command
from app.core.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
USER_ID = "a" * 32


def _config(database_path: Path) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def test_0004_adds_user_locale_with_ru_default(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "locale.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0003_owner_backfill")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, refresh_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "old@example.com", "hash", "Owner", 1, 1, 0),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            locale = connection.execute("SELECT locale FROM users").fetchone()[0]

        assert locale == "ru"
    finally:
        get_settings.cache_clear()


def test_0003_backfills_owner_and_repairs_summary(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "upgrade.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0002_security_memory")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, refresh_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "old@example.com", "hash", "Owner", 1, 0, 0),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("b" * 32, USER_ID, "Old", "test-model", "partial", 5, 0, 0),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("c" * 32, USER_ID, "Empty", "test-model", "", 3, 0, 0),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            owner = connection.execute("SELECT is_owner FROM users").fetchone()[0]
            partial = connection.execute(
                "SELECT summary, summary_through_sequence FROM conversations WHERE id = ?",
                ("b" * 32,),
            ).fetchone()
            empty = connection.execute(
                "SELECT summary, summary_through_sequence FROM conversations WHERE id = ?",
                ("c" * 32,),
            ).fetchone()

        assert owner == 1
        assert partial == ("partial", 0)
        assert empty == (None, 0)
    finally:
        get_settings.cache_clear()
