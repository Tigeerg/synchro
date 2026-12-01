from __future__ import annotations

import uuid

import pytest

from app.models.user import User
from app.schemas.server_connections import (
    ServerConnectionCreate,
    ServerConnectionUpdate,
)
from app.services.server_connections import (
    create_connection,
    delete_connection,
    list_connections,
    update_connection,
)
from app.services.ssh_client import (
    SSHError,
    is_dangerous_command,
    masked_command,
    masked_text,
)
from app.skills.handlers import SkillError, ssh_daemon, ssh_list, ssh_run
from tests.conftest import register_second_user
from tests.test_chat_skills import _conversation_context


async def _make_connection(
    app,
    owner: dict,
    *,
    name: str = "VPN-сервер",
    auth_kind: str = "password",
    password: str = "supersecret-pass-42",
    host: str = "203.0.113.10",
) -> object:
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        return await create_connection(
            session,
            app.state.settings,
            user,
            ServerConnectionCreate(
                name=name,
                host=host,
                port=22,
                username="root",
                auth_kind=auth_kind,  # type: ignore[arg-type]
                password=password,
            ),
        )


# --- ssh_client unit behaviour ------------------------------------------------


def test_is_dangerous_command_matches_contract_patterns() -> None:
    assert is_dangerous_command("reboot")
    assert is_dangerous_command("rm -rf /opt/app")
    assert is_dangerous_command("systemctl stop nginx")
    assert is_dangerous_command("ufw disable")
    assert is_dangerous_command("docker rm -f web")
    # Normal maintenance is NOT dangerous: false positives block real work.
    assert not is_dangerous_command("systemctl restart bot")
    assert not is_dangerous_command("docker ps")
    assert not is_dangerous_command("python3 -m pip install -r requirements.txt")


def test_masked_command_and_text_hide_secrets() -> None:
    values = {"password": "supersecret-pass-42"}
    assert masked_command("echo supersecret-pass-42", values) == "echo …"
    out = masked_text("token=supersecret-pass-42\nok", values)
    assert "supersecret" not in out
    assert "ok" in out
    # Values shorter than the threshold are never masked (no accidental noise).
    assert masked_text("password", {"password": "abc"}) == "password"


def test_ssh_error_is_user_presentable() -> None:
    error = SSHError("SSH: не прошла аутентификация (ключ/пароль)")
    assert "не прошла аутентификация" in str(error.args[0])


# --- CRUD scoping -------------------------------------------------------------


async def test_connection_crud_scopes_and_updates(app, owner: dict) -> None:
    connection = await _make_connection(app, owner)
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        listed = await list_connections(session, user)
        assert [str(row.id) for row in listed] == [str(connection.id)]

        updated = await update_connection(
            session,
            app.state.settings,
            user,
            connection.id,  # type: ignore[arg-type]
            ServerConnectionUpdate(name="VPN-сервер 2", host="203.0.113.20"),
        )
        assert updated.host == "203.0.113.20"
        # Untouched auth survives a partial update (no accidental wipe).
        assert updated.has_auth is True
        assert updated.auth_hint

        await delete_connection(session, user, connection.id)  # type: ignore[arg-type]
        assert (await list_connections(session, user)) == []


# --- skills -------------------------------------------------------------------


async def test_ssh_list_returns_only_own_profiles(app, owner: dict, client) -> None:
    connection = await _make_connection(app, owner)
    other = await register_second_user(client)
    await _make_connection(
        app, other, name="чужой", password="other-pass-1234", host="198.51.100.9"
    )

    context = await _conversation_context(app, owner)
    result = await ssh_list(context, {})
    items = (result.payload or {})["items"]
    assert [str(item["id"]) for item in items] == [str(connection.id)]
    assert items[0]["name"] == "VPN-сервер"
    assert items[0]["has_auth"] is True


async def test_ssh_run_requires_confirmation(app, owner: dict) -> None:
    connection = await _make_connection(app, owner)
    context = await _conversation_context(app, owner)
    with pytest.raises(SkillError, match="требует подтверждения"):
        await ssh_run(
            context,
            {"connection_id": str(connection.id), "command": "echo ok"},
        )


async def test_ssh_run_masks_secret_in_output_and_marks_dangerous(
    app, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ssh_client as ssh_client_module
    from app.services.ssh_client import SSHResult

    connection = await _make_connection(app, owner)  # password: supersecret-pass-42
    context = await _conversation_context(app, owner)

    async def fake_run(connection_obj, secrets_key, command, timeout_seconds):
        return SSHResult(
            exit_code=0,
            stdout="token=supersecret-pass-42\nready",
            stderr="",
            duration=0.4,
            timed_out=False,
        )

    monkeypatch.setattr(ssh_client_module, "run_ssh_command", fake_run)
    result = await ssh_run(
        context,
        {
            "confirm": True,
            "connection_id": str(connection.id),
            "command": "reboot",
        },
    )
    payload = result.payload or {}
    assert payload["dangerous"] is True
    assert "supersecret-pass-42" not in str(payload["stdout"])
    assert "ready" in str(payload["stdout"])
    assert payload["exit_code"] == 0
    assert "VPN-сервер" in result.summary


async def test_ssh_run_foreign_profile_is_rejected(app, owner: dict, client) -> None:
    other = await register_second_user(client)
    foreign = await _make_connection(app, other, name="чужой-профиль", password="p" * 12)
    context = await _conversation_context(app, owner)
    # Same "not found" for foreign and missing profiles: no existence leak.
    with pytest.raises(SkillError, match="не найден"):
        await ssh_run(
            context,
            {
                "confirm": True,
                "connection_id": str(foreign.id),
                "command": "echo ok",
            },
        )


async def test_ssh_daemon_unit_installs_and_starts(
    app, owner: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ssh_client as ssh_client_module
    from app.services.ssh_client import SSHResult

    connection = await _make_connection(app, owner)
    context = await _conversation_context(app, owner)
    written: dict[str, str] = {}

    async def fake_write(connection_obj, secrets_key, path, content, allowed_root=None):
        written[path] = content

    async def fake_run(connection_obj, secrets_key, command, timeout_seconds):
        assert "daemon-reload" in command
        assert "enable --now" in command
        return SSHResult(exit_code=0, stdout="", stderr="", duration=0.2, timed_out=False)

    monkeypatch.setattr(ssh_client_module, "write_ssh_file", fake_write)
    monkeypatch.setattr(ssh_client_module, "run_ssh_command", fake_run)

    result = await ssh_daemon(
        context,
        {
            "confirm": True,
            "connection_id": str(connection.id),
            "mode": "unit",
            "unit_name": "bot",
            "exec_start": "/usr/bin/python3 /opt/bot/bot.py",
            "workdir": "/opt/bot",
        },
    )
    assert "bot.service установлен и запущен" in result.summary
    unit = written["/etc/systemd/system/bot.service"]
    assert "[Service]" in unit
    assert "ExecStart=/usr/bin/python3 /opt/bot/bot.py" in unit


async def test_ssh_daemon_rejects_bad_unit_name(app, owner: dict) -> None:
    connection = await _make_connection(app, owner)
    context = await _conversation_context(app, owner)
    with pytest.raises(SkillError, match="unit_name"):
        await ssh_daemon(
            context,
            {
                "confirm": True,
                "connection_id": str(connection.id),
                "mode": "unit",
                "unit_name": "Bad Unit!",
                "command": "x",
            },
        )
