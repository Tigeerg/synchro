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


def test_0005_projects_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "projects.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    conversation_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0004_user_locale")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "old@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, "Old chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            old_chat = connection.execute(
                "SELECT project_id, agent_key FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()

        assert "projects" in tables
        assert {"project_id", "agent_key"} <= columns
        assert old_chat == (None, None)

        command.downgrade(config, "0004_user_locale")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            remaining = connection.execute("SELECT id, title FROM conversations").fetchall()

        assert "projects" not in tables
        assert not ({"project_id", "agent_key"} & columns)
        assert remaining == [(conversation_id, "Old chat")]
    finally:
        get_settings.cache_clear()


def test_0007_provider_profiles_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "provider_profiles.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    profile_id = "d" * 32
    project_id = "e" * 32
    conversation_id = "f" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0006_tool_runs")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "old@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO projects "
                "(id, user_id, name, preset_key, default_agent_key, agent_keys) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, USER_ID, "Legacy", "personal_assistant", "curator", "[]"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, "Legacy chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            project_columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            conversation_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversations)")
            }
            profile_indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(provider_profiles)")
            }
            project_indexes = {row[1] for row in connection.execute("PRAGMA index_list(projects)")}
            conversation_indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(conversations)")
            }
            project_fks = connection.execute("PRAGMA foreign_key_list(projects)").fetchall()
            conversation_fks = connection.execute(
                "PRAGMA foreign_key_list(conversations)"
            ).fetchall()

            connection.execute(
                "INSERT INTO provider_profiles "
                "(id, user_id, name, kind, base_url, api_key_encrypted, api_key_hint, "
                "models, default_model, prices, enabled) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    USER_ID,
                    "Primary",
                    "mock",
                    None,
                    "ciphertext",
                    "1234",
                    '["m1"]',
                    "m1",
                    "{}",
                    1,
                ),
            )
            connection.execute(
                "UPDATE projects SET provider_profile_id = ? WHERE id = ?",
                (profile_id, project_id),
            )
            connection.execute(
                "UPDATE conversations SET provider_profile_id = ? WHERE id = ?",
                (profile_id, conversation_id),
            )
            connection.commit()

            linked_project = connection.execute(
                "SELECT provider_profile_id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()[0]
            linked_chat = connection.execute(
                "SELECT provider_profile_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()[0]

            connection.execute("DELETE FROM provider_profiles WHERE id = ?", (profile_id,))
            connection.commit()
            detached_project = connection.execute(
                "SELECT provider_profile_id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()[0]
            detached_chat = connection.execute(
                "SELECT provider_profile_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()[0]

        assert "provider_profiles" in tables
        assert "provider_profile_id" in project_columns
        assert "provider_profile_id" in conversation_columns
        assert "ix_provider_profiles_user_id" in profile_indexes
        assert "ix_projects_provider_profile_id" in project_indexes
        assert "ix_conversations_provider_profile_id" in conversation_indexes
        assert any(fk[2] == "provider_profiles" and fk[6] == "SET NULL" for fk in project_fks)
        assert any(fk[2] == "provider_profiles" and fk[6] == "SET NULL" for fk in conversation_fks)
        assert linked_project == profile_id
        assert linked_chat == profile_id
        assert detached_project is None
        assert detached_chat is None

        command.downgrade(config, "0006_tool_runs")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            project_columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            conversation_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(conversations)")
            }
            remaining_projects = connection.execute("SELECT id FROM projects").fetchall()
            remaining_chats = connection.execute("SELECT id FROM conversations").fetchall()

        assert "provider_profiles" not in tables
        assert "provider_profile_id" not in project_columns
        assert "provider_profile_id" not in conversation_columns
        assert remaining_projects == [(project_id,)]
        assert remaining_chats == [(conversation_id,)]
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


def test_0010_model_providers_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "model_providers.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    profile_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0009_conversation_presets")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "labels@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO provider_profiles "
                "(id, user_id, name, kind, base_url, api_key_encrypted, api_key_hint, "
                "models, default_model, prices, enabled) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    USER_ID,
                    "Primary",
                    "openai_compatible",
                    "https://api.aitunnel.ru/v1",
                    "ciphertext",
                    "1234",
                    '["gpt-4o"]',
                    "gpt-4o",
                    "{}",
                    1,
                ),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            labels = connection.execute(
                "SELECT model_providers FROM provider_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()[0]

        assert "model_providers" in columns
        assert labels == "{}"

        command.downgrade(config, "0009_conversation_presets")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            remaining = connection.execute(
                "SELECT models, prices FROM provider_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()

        assert "model_providers" not in columns
        assert remaining == ('["gpt-4o"]', "{}")
    finally:
        get_settings.cache_clear()


def test_0018_adds_is_system_column(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "system_projects.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    project_id = "9" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0017_branches")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "sys@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO projects "
                "(id, user_id, name, preset_key, default_agent_key, agent_keys) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, USER_ID, "Existing", "personal_assistant", "curator", "[]"),
            )
            connection.commit()

        command.upgrade(config, "0018_projects_system")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            is_system = connection.execute(
                "SELECT is_system FROM projects WHERE id = ?", (project_id,)
            ).fetchone()[0]

        assert "is_system" in columns
        assert is_system == 0

        command.downgrade(config, "0017_branches")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            remaining = connection.execute(
                "SELECT id, name FROM projects WHERE id = ?", (project_id,)
            ).fetchone()

        assert "is_system" not in columns
        assert remaining == (project_id, "Existing")
    finally:
        get_settings.cache_clear()


def test_0019_adds_project_instructions_column(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "project_rules.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    project_id = "7" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0018_projects_system")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "rules@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO projects "
                "(id, user_id, name, preset_key, default_agent_key, agent_keys) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, USER_ID, "Existing", "personal_assistant", "curator", "[]"),
            )
            connection.commit()

        command.upgrade(config, "0019_project_rules")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}
            instructions = connection.execute(
                "SELECT instructions FROM projects WHERE id = ?", (project_id,)
            ).fetchone()[0]

        assert "instructions" in columns
        assert instructions is None

        command.downgrade(config, "0018_projects_system")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}

        assert "instructions" not in columns
    finally:
        get_settings.cache_clear()


def test_0035_image_model_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "image_model.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    conversation_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0034_ctx_windows")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "image@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, "Old chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            value = connection.execute(
                "SELECT image_model FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()[0]

        assert "image_model" in columns
        assert value is None

        command.downgrade(config, "0034_ctx_windows")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            remaining = connection.execute(
                "SELECT id, title FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()

        assert "image_model" not in columns
        assert remaining == (conversation_id, "Old chat")
    finally:
        get_settings.cache_clear()


def test_0037_discovered_models_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "discovered_models.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    profile_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0036_research_mode")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO provider_profiles "
                "(user_id, name, kind, models, model_providers, default_model, "
                " prices, model_context_windows, enabled, id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    USER_ID,
                    "old-profile",
                    "mock",
                    "[]",
                    "{}",
                    "test-model",
                    "{}",
                    "{}",
                    1,
                    profile_id,
                ),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            value = connection.execute(
                "SELECT discovered_models FROM provider_profiles WHERE id = ?", (profile_id,)
            ).fetchone()[0]

        assert "discovered_models" in columns
        assert value is None

        command.downgrade(config, "0036_research_mode")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            remaining = connection.execute(
                "SELECT id, name FROM provider_profiles WHERE id = ?", (profile_id,)
            ).fetchone()

        assert "discovered_models" not in columns
        assert remaining == (profile_id, "old-profile")
    finally:
        get_settings.cache_clear()


def test_0036_research_mode_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "research_mode.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    conversation_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0035_image_model")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "research@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, "Old chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            value = connection.execute(
                "SELECT research_mode FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()[0]

        assert "research_mode" in columns
        assert value == 0

        command.downgrade(config, "0035_image_model")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(conversations)")}
            remaining = connection.execute(
                "SELECT id, title FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()

        assert "research_mode" not in columns
        assert remaining == (conversation_id, "Old chat")
    finally:
        get_settings.cache_clear()


def test_0033_user_presets_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "user_presets.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    preset_id = "9" * 32
    user_id = "b" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0032_agent_task_mcp")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, "presets@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            user_presets_cols = {
                row[1] for row in connection.execute("PRAGMA table_info(user_presets)")
            }
            preset_roles_cols = {
                row[1] for row in connection.execute("PRAGMA table_info(user_preset_roles)")
            }
            user_roles_cols = {
                row[1] for row in connection.execute("PRAGMA table_info(user_roles)")
            }
            indexes = {tuple(r) for r in connection.execute("PRAGMA index_list(user_roles)")}
            connection.execute(
                "INSERT INTO user_presets "
                "(id, user_id, name, base_preset_key, replace_instructions, enabled, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (preset_id, user_id, "Copy", "personal_assistant", 0, 1),
            )
            connection.commit()

        assert {
            "id",
            "user_id",
            "name",
            "description",
            "base_preset_key",
            "override_instructions",
            "replace_instructions",
            "enabled",
            "created_at",
            "updated_at",
        } <= user_presets_cols
        assert {
            "id",
            "user_preset_id",
            "role_key",
            "user_role_key",
            "extra_skills",
            "overrides",
            "model",
            "position",
            "enabled",
        } <= preset_roles_cols
        assert {
            "id",
            "user_id",
            "key",
            "name",
            "system_prompt",
            "skills",
            "created_at",
            "updated_at",
        } <= user_roles_cols
        assert "uq_user_roles_user_key" in {row[1]: row for row in indexes} or any(
            row[2] and row[3] == "u" for row in indexes
        )

        command.downgrade(config, "0032_agent_task_mcp")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

        assert "user_presets" not in tables
        assert "user_preset_roles" not in tables
        assert "user_roles" not in tables
    finally:
        get_settings.cache_clear()


def test_0038_user_default_image_model_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "user_default_image_model.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0037_discovered_models")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "img@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            value = connection.execute(
                "SELECT default_image_model FROM users WHERE id = ?", (USER_ID,)
            ).fetchone()[0]

        assert "default_image_model" in columns
        assert value is None

        command.downgrade(config, "0037_discovered_models")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            remaining = connection.execute(
                "SELECT id, email FROM users WHERE id = ?", (USER_ID,)
            ).fetchone()

        assert "default_image_model" not in columns
        assert remaining == (USER_ID, "img@example.com")
    finally:
        get_settings.cache_clear()


def test_0039_model_preferences_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "model_preferences.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0038_user_default_image_model")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "prefs@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            value = connection.execute(
                "SELECT model_preferences FROM users WHERE id = ?", (USER_ID,)
            ).fetchone()[0]

        assert "model_preferences" in columns
        # Pre-migration rows are backfilled to an empty map by the server default.
        assert value == "{}"

        command.downgrade(config, "0038_user_default_image_model")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            remaining = connection.execute(
                "SELECT id, email FROM users WHERE id = ?", (USER_ID,)
            ).fetchone()

        assert "model_preferences" not in columns
        assert remaining == (USER_ID, "prefs@example.com")
    finally:
        get_settings.cache_clear()


def test_0040_profile_category_models_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "profile_category_models.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    profile_id = "e" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0039_model_preferences")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO provider_profiles "
                "(user_id, name, kind, models, model_providers, default_model, "
                " prices, model_context_windows, enabled, id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    USER_ID,
                    "old-profile",
                    "mock",
                    '["m1"]',
                    "{}",
                    "m1",
                    "{}",
                    "{}",
                    1,
                    profile_id,
                ),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit (63 chars).
        from alembic.script import ScriptDirectory

        heads = ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            values = connection.execute(
                "SELECT image_models, video_models, speech_models "
                "FROM provider_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()

        assert {"image_models", "video_models", "speech_models"} <= columns
        # Pre-migration rows are backfilled to empty arrays by the server default.
        assert values == ("[]", "[]", "[]")

        command.downgrade(config, "0039_model_preferences")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            remaining = connection.execute(
                "SELECT id, name FROM provider_profiles WHERE id = ?", (profile_id,)
            ).fetchone()

        assert not ({"image_models", "video_models", "speech_models"} & columns)
        assert remaining == (profile_id, "old-profile")
    finally:
        get_settings.cache_clear()


def test_0042_image_usage_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "image_usage.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0041_profile_category_defaults")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "imgusage@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            columns = {row[1] for row in connection.execute("PRAGMA table_info(image_usage)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(image_usage)")}
            connection.execute(
                "INSERT INTO image_usage "
                "(id, user_id, provider, model, images, cost_rub, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                ("0" * 32, USER_ID, "openai_compatible", "img-a", 2, 0.5),
            )
            connection.commit()
            row = connection.execute(
                "SELECT provider, model, images, cost_rub FROM image_usage"
            ).fetchone()

        assert "image_usage" in tables
        assert {"id", "user_id", "provider", "model", "images", "cost_rub"} <= columns
        assert "ix_image_usage_user_id" in indexes
        assert "ix_image_usage_user_created" in indexes
        assert row == ("openai_compatible", "img-a", 2, 0.5)

        command.downgrade(config, "0041_profile_category_defaults")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

        assert "image_usage" not in tables
    finally:
        get_settings.cache_clear()


def test_0043_image_usage_conversation_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "image_usage_conversation.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    conversation_id = "c" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0042_image_usage")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "imgconv@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.execute(
                "INSERT INTO conversations "
                "(id, user_id, title, model, summary_through_sequence, pinned, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (conversation_id, USER_ID, "Old chat", "test-model", 0, 0, 0),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(image_usage)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(image_usage)")}
            connection.execute(
                "INSERT INTO image_usage "
                "(id, user_id, conversation_id, provider, model, images, cost_rub, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                ("0" * 32, USER_ID, conversation_id, "openai_compatible", "img-a", 2, 0.5),
            )
            connection.commit()
            row = connection.execute("SELECT provider, conversation_id FROM image_usage").fetchone()
            # Conversation deletion clears the link but keeps the ledger row.
            connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            connection.commit()
            detached = connection.execute("SELECT conversation_id FROM image_usage").fetchone()

        assert "conversation_id" in columns
        assert "ix_image_usage_conversation_id" in indexes
        assert row == ("openai_compatible", conversation_id)
        assert detached == (None,)

        command.downgrade(config, "0042_image_usage")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(image_usage)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(image_usage)")}
            remaining = connection.execute("SELECT model, images FROM image_usage").fetchall()

        assert "conversation_id" not in columns
        assert "ix_image_usage_conversation_id" not in indexes
        assert remaining == [("img-a", 2)]
    finally:
        get_settings.cache_clear()


def test_0044_invites_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "invites.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    invite_id = "a1" * 16
    try:
        config = _config(database_path)
        command.upgrade(config, "0043_image_usage_conversation")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "invites@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            invite_columns = {row[1] for row in connection.execute("PRAGMA table_info(invites)")}
            user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            invite_indexes = {row[1] for row in connection.execute("PRAGMA index_list(invites)")}
            user_indexes = {row[1] for row in connection.execute("PRAGMA index_list(users)")}
            connection.execute(
                "INSERT INTO invites "
                "(id, code_hash, code_hint, created_by, tier, max_uses, used_count, "
                "revoked, default_token_limit, default_cost_limit, note, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    invite_id,
                    "h" * 64,
                    "1234",
                    USER_ID,
                    "managed",
                    10,
                    0,
                    0,
                    5000,
                    12.5,
                    "beta",
                ),
            )
            connection.commit()
            invite_row = connection.execute(
                "SELECT tier, max_uses, used_count, revoked, default_token_limit, "
                "default_cost_limit, note FROM invites WHERE id = ?",
                (invite_id,),
            ).fetchone()
            tier = connection.execute("SELECT tier FROM users").fetchone()[0]

        assert "invites" in tables
        assert {
            "id",
            "code_hash",
            "code_hint",
            "created_by",
            "tier",
            "max_uses",
            "used_count",
            "revoked",
            "default_token_limit",
            "default_cost_limit",
            "expires_at",
            "note",
        } <= invite_columns
        assert {"tier", "invite_id"} <= user_columns
        assert "ix_invites_code_hash" in invite_indexes
        assert "ix_invites_created_by" in invite_indexes
        assert "ix_invites_created_at" in invite_indexes
        assert "ix_users_invite_id" in user_indexes
        assert invite_row == ("managed", 10, 0, 0, 5000, 12.5, "beta")
        assert tier == "byok"  # pre-migration rows default to byok

        command.downgrade(config, "0043_image_usage_conversation")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            remaining = connection.execute(
                "SELECT email FROM users WHERE id = ?", (USER_ID,)
            ).fetchone()

        assert "invites" not in tables
        assert not ({"tier", "invite_id"} & user_columns)
        assert remaining == ("invites@example.com",)
    finally:
        get_settings.cache_clear()


def test_0050_invite_code_encrypted_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "invite_code_encrypted.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0049_provider_billing")

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars. The single head is now
        # ``0050_invite_code_encrypted``.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(invites)")}

        assert "code_encrypted" in columns

        command.downgrade(config, "0049_provider_billing")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(invites)")}

        assert "code_encrypted" not in columns
    finally:
        get_settings.cache_clear()


def test_0041_profile_category_defaults_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "profile_category_defaults.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    profile_id = "f" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0040_profile_category_models")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO provider_profiles "
                "(user_id, name, kind, models, image_models, video_models, speech_models, "
                "model_providers, default_model, prices, model_context_windows, enabled, "
                "id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    USER_ID,
                    "defaults-profile",
                    "mock",
                    '["m1"]',
                    '["img-a"]',
                    '["vid-1"]',
                    '["speech-a"]',
                    "{}",
                    "m1",
                    "{}",
                    "{}",
                    1,
                    profile_id,
                ),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps provider-profile revisions at 63 chars.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            values = connection.execute(
                "SELECT default_image_model, default_video_model, default_audio_model "
                "FROM provider_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()

        assert {"default_image_model", "default_video_model", "default_audio_model"} <= columns
        # Pre-migration rows default to NULL (no per-category default chosen).
        assert values == (None, None, None)

        command.downgrade(config, "0040_profile_category_models")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")}
            remaining = connection.execute(
                "SELECT id, name FROM provider_profiles WHERE id = ?", (profile_id,)
            ).fetchone()

        assert not ({"default_image_model", "default_video_model", "default_audio_model"} & columns)
        assert remaining == (profile_id, "defaults-profile")
    finally:
        get_settings.cache_clear()


def test_0045_platform_providers_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "platform_providers.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    # Revision id must stay within Postgres' identifier limit; the project
    # convention caps revisions at 63 chars.
    from alembic.script import ScriptDirectory

    try:
        config = _config(database_path)
        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "0044_invites")

        with sqlite3.connect(database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            assert "tier" in columns  # 0044 baseline present

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(platform_providers)")
            }
            indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(platform_providers)")
            }
            connection.execute(
                "INSERT INTO platform_providers "
                "(id, name, kind, base_url, api_key_encrypted, api_key_hint, models, "
                "default_model, prices, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    "0" * 32,
                    "Platform",
                    "openai_compatible",
                    "https://api.aitunnel.ru/v1",
                    "cipher-here",
                    "1234",
                    '["gpt-4o"]',
                    "gpt-4o",
                    '{"gpt-4o": [10, 20]}',
                    1,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT name, kind, base_url, api_key_encrypted, api_key_hint, "
                "default_model, enabled FROM platform_providers"
            ).fetchone()

        assert "platform_providers" in tables
        assert {
            "id",
            "name",
            "kind",
            "base_url",
            "api_key_encrypted",
            "api_key_hint",
            "models",
            "default_model",
            "prices",
            "enabled",
            "created_at",
            "updated_at",
        } <= columns
        assert "ix_platform_providers_created_at" in indexes
        assert row == (
            "Platform",
            "openai_compatible",
            "https://api.aitunnel.ru/v1",
            "cipher-here",
            "1234",
            "gpt-4o",
            1,
        )

        command.downgrade(config, "0044_invites")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

        assert "platform_providers" not in tables
    finally:
        get_settings.cache_clear()


def test_0047_user_preset_access_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "user_preset_access.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    user_id = "b" * 32
    try:
        config = _config(database_path)
        command.upgrade(config, "0046_user_platform_access")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, "access@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(user_preset_access)")
            }
            indexes = {
                row[1] for row in connection.execute("PRAGMA index_list(user_preset_access)")
            }
            connection.execute(
                "INSERT INTO user_preset_access "
                "(id, user_id, preset_key, granted_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                ("0" * 32, user_id, "legal", user_id),
            )
            connection.commit()
            row = connection.execute(
                "SELECT preset_key, granted_by FROM user_preset_access"
            ).fetchone()
            unique_names = {
                row[1] for row in connection.execute("PRAGMA index_list(user_preset_access)")
            }

        assert "user_preset_access" in tables
        assert {"id", "user_id", "preset_key", "granted_by"} <= columns
        assert "ix_user_preset_access_user_id" in indexes
        assert row == ("legal", user_id)
        # Unique constraint on (user_id, preset_key) is captured by SQLite's
        # auto index (name is table-derived); PostgreSQL keeps the explicit name.
        assert "uq_user_preset_access_user_key" in unique_names or any(
            name.startswith("sqlite_autoindex_user_preset_access") for name in unique_names
        )

        command.downgrade(config, "0046_user_platform_access")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

        assert "user_preset_access" not in tables
    finally:
        get_settings.cache_clear()


def test_0048_platform_provider_categories_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "platform_provider_categories.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0047_user_preset_access")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO platform_providers "
                "(id, name, kind, base_url, api_key_encrypted, api_key_hint, models, "
                "default_model, prices, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (
                    "0" * 32,
                    "Platform",
                    "openai_compatible",
                    "https://api.aitunnel.ru/v1",
                    None,
                    None,
                    '["gpt-4o"]',
                    "gpt-4o",
                    '{"gpt-4o": [10, 20]}',
                    1,
                ),
            )
            connection.commit()

        # Revision id must stay within Postgres' identifier limit; the project
        # convention caps revisions at 63 chars. The single head is
        # ``0049_provider_billing``, which the parallel billing task chains
        # after this migration (0048). Upgrading to ``head`` therefore runs
        # this migration too, exercising the columns below.
        from alembic.script import ScriptDirectory

        script = ScriptDirectory(str(BACKEND_DIR / "alembic"))
        heads = script.get_heads()
        assert len(heads) == 1
        assert len(heads[0]) <= 63

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(platform_providers)")
            }
            row = connection.execute(
                "SELECT image_models, video_models, speech_models, "
                "default_image_model, default_video_model, default_audio_model "
                "FROM platform_providers"
            ).fetchone()

        assert {
            "image_models",
            "video_models",
            "speech_models",
            "default_image_model",
            "default_video_model",
            "default_audio_model",
        } <= columns
        # Pre-migration rows read back as empty lists / NULL defaults.
        assert row == ("[]", "[]", "[]", None, None, None)

        command.downgrade(config, "0047_user_preset_access")

        with sqlite3.connect(database_path) as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(platform_providers)")
            }

        assert not (
            {
                "image_models",
                "video_models",
                "speech_models",
                "default_image_model",
                "default_video_model",
                "default_audio_model",
            }
            & columns
        )
        # The provider row itself survives the downgrade.
        with sqlite3.connect(database_path) as connection:
            count = connection.execute("SELECT COUNT(*) FROM platform_providers").fetchone()[0]
        assert count == 1
    finally:
        get_settings.cache_clear()


def test_0051_stt_usage_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "stt_usage.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    try:
        config = _config(database_path)
        command.upgrade(config, "0050_invite_code_encrypted")

        with sqlite3.connect(database_path) as connection:
            connection.execute(
                "INSERT INTO users "
                "(id, email, password_hash, display_name, is_active, is_owner, "
                "refresh_version, locale) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (USER_ID, "stt@example.com", "hash", "Owner", 1, 1, 0, "ru"),
            )
            connection.commit()

        command.upgrade(config, "head")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            columns = {row[1] for row in connection.execute("PRAGMA table_info(stt_usage)")}
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(stt_usage)")}
            connection.execute(
                "INSERT INTO stt_usage "
                "(id, user_id, provider, seconds, cost_rub, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                ("0" * 32, USER_ID, "yandex", 120, 1.5),
            )
            connection.commit()
            row = connection.execute(
                "SELECT user_id, provider, seconds, cost_rub FROM stt_usage"
            ).fetchone()

        assert "stt_usage" in tables
        assert {"id", "user_id", "provider", "seconds", "cost_rub"} <= columns
        assert "ix_stt_usage_user_created" in indexes
        assert "ix_stt_usage_user_id" in indexes
        assert row == (USER_ID, "yandex", 120, 1.5)

        command.downgrade(config, "0050_invite_code_encrypted")

        with sqlite3.connect(database_path) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }

        assert "stt_usage" not in tables
    finally:
        get_settings.cache_clear()


def test_0076_agent_execution_journal_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "agent_journal.db"
    monkeypatch.setenv("SYNCHRO_DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    monkeypatch.setenv("SYNCHRO_JWT_SECRET", "test-secret-at-least-32-characters-long")
    get_settings.cache_clear()

    tables = ("agent_runs", "agent_steps", "agent_tool_calls", "agent_tool_results")
    try:
        config = _config(database_path)
        command.upgrade(config, "0075_pending_tool_lifecycle")
        with sqlite3.connect(database_path) as connection:
            before = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert not (set(tables) & before)

        command.upgrade(config, "head")
        with sqlite3.connect(database_path) as connection:
            after = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            run_columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")}
            call_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(agent_tool_calls)")
            }
        assert set(tables) <= after
        assert {"status", "last_seq", "assistant_message_id", "branch_id"} <= run_columns
        assert {"skill_key", "args_digest", "pending_tool_id", "branch_id"} <= call_columns

        command.downgrade(config, "0075_pending_tool_lifecycle")
        with sqlite3.connect(database_path) as connection:
            final = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        assert not (set(tables) & final)
    finally:
        get_settings.cache_clear()
