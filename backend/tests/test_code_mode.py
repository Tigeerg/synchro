"""Code-mode foundation: apply_diff edits a sandbox file with a visible diff."""

from __future__ import annotations

import uuid

import pytest

from app.services.code_sandbox import (
    cleanup_workspace,
    read_workspace_file,
    write_workspace_file,
)
from app.skills.handlers import HANDLERS, SkillContext, SkillError


class _Conv:
    def __init__(self) -> None:
        self.id = uuid.uuid4()


def _context(app, conversation: _Conv) -> SkillContext:
    return SkillContext(
        session=None,  # type: ignore[arg-type]
        user=None,  # type: ignore[arg-type]
        conversation=conversation,  # type: ignore[arg-type]
        settings=app.state.settings,
    )


async def test_apply_diff_replaces_unique_fragment(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "m.py", "def f():\n    return 1\n")
    try:
        result = await HANDLERS["apply_diff"](
            _context(app, conversation),
            {"path": "m.py", "old": "return 1", "new": "return 2"},
        )
        assert "Правка применена" in result.summary
        assert result.payload is not None
        assert "+1" in result.summary
        assert result.payload.get("checkpoint")
        content = read_workspace_file(workspace, "m.py")["content"]
        assert "return 2" in content
    finally:
        cleanup_workspace(workspace)


async def test_apply_diff_rejects_ambiguous_fragment(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "m.py", "x = 1\nx = 1\n")
    try:
        with pytest.raises(SkillError, match="встречается"):
            await HANDLERS["apply_diff"](
                _context(app, conversation), {"path": "m.py", "old": "x = 1", "new": "x = 2"}
            )
    finally:
        cleanup_workspace(workspace)


def test_pytest_command_allowlist() -> None:
    from app.services.code_sandbox import run_workspace_command

    ws = "allowlistws12"
    bad_flag = run_workspace_command(ws, ["pytest", "--pdb"])
    assert bad_flag["status"] == "failed"
    bad_path = run_workspace_command(ws, ["pytest", "../outside"])
    assert bad_path["status"] == "failed"
    ok = run_workspace_command(ws, ["pytest", "-q"])
    assert ok.get("error") != "pytest flag not allowed"


async def test_run_project_build_python(app) -> None:
    import shutil

    if shutil.which("python") is None:
        pytest.skip("python is not on PATH")
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "ok_module.py", "value = 1\n")
    try:
        result = await HANDLERS["run_project_build"](
            _context(app, conversation), {"kind": "python"}
        )
        assert "Сборка" in result.summary
        assert result.payload is not None and result.payload.get("kind") == "python"
    finally:
        cleanup_workspace(workspace)


async def test_checkpoint_create_list_restore(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "a.txt", "original")
    try:
        created = await HANDLERS["create_checkpoint"](_context(app, conversation), {"name": "cp1"})
        assert "создан" in created.summary
        assert created.payload is not None and created.payload["name"] == "cp1"

        write_workspace_file(workspace, "a.txt", "changed")
        listed = await HANDLERS["list_checkpoints"](_context(app, conversation), {})
        assert listed.payload is not None and "cp1" in listed.payload["items"]

        restored = await HANDLERS["restore_checkpoint"](
            _context(app, conversation), {"name": "cp1"}
        )
        assert "Восстановлен" in restored.summary
        assert read_workspace_file(workspace, "a.txt")["content"] == "original"
    finally:
        cleanup_workspace(workspace)


async def test_git_cycle_in_workspace(app) -> None:
    import shutil

    if shutil.which("git") is None:
        pytest.skip("git is not installed on this machine")
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "a.txt", "hello")
    try:
        committed = await HANDLERS["git_commit"](
            _context(app, conversation), {"message": "initial commit"}
        )
        assert "Коммит" in committed.summary
        status = await HANDLERS["git_status"](_context(app, conversation), {})
        assert status.payload is not None
        write_workspace_file(workspace, "a.txt", "hello again")
        modified = await HANDLERS["git_status"](_context(app, conversation), {})
        assert modified.payload is not None
        assert "a.txt" in str(modified.payload.get("status", ""))
    finally:
        cleanup_workspace(workspace)


async def test_apply_diff_reports_syntax_diagnostics(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "m.py", "def f():\n    return 1\n")
    try:
        broken = await HANDLERS["apply_diff"](
            _context(app, conversation),
            {"path": "m.py", "old": "return 1", "new": "return ("},
        )
        assert broken.payload is not None
        assert broken.payload["syntax_ok"] is False
        assert broken.payload["diagnostics"][0]["line"] >= 1
        assert "синтаксис: строка" in broken.summary

        fixed = await HANDLERS["apply_diff"](
            _context(app, conversation),
            {"path": "m.py", "old": "return (", "new": "return 2"},
        )
        assert fixed.payload is not None
        assert fixed.payload["syntax_ok"] is True
        assert "diagnostics" not in fixed.payload
        assert "синтаксис" not in fixed.summary
    finally:
        cleanup_workspace(workspace)


async def test_apply_diff_rejects_missing_fragment(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "m.py", "print('a')\n")
    try:
        with pytest.raises(SkillError, match="не найден"):
            await HANDLERS["apply_diff"](
                _context(app, conversation), {"path": "m.py", "old": "nope", "new": "x"}
            )
    finally:
        cleanup_workspace(workspace)


async def test_code_diagnostics_reports_syntax_error_and_clean_file(app) -> None:
    conversation = _Conv()
    workspace = str(conversation.id)
    write_workspace_file(workspace, "ok.py", "def f():\n    return 1\n")
    write_workspace_file(workspace, "bad.py", "def f(:\n    pass\n")
    write_workspace_file(workspace, "broken.json", '{"a": }\n')
    write_workspace_file(workspace, "README.md", "# Notes\n")
    try:
        ok = await HANDLERS["code_diagnostics"](_context(app, conversation), {"path": "ok.py"})
        assert ok.summary.startswith("Синтаксис в порядке")
        assert ok.payload is not None and ok.payload["ok"] is True

        bad = await HANDLERS["code_diagnostics"](_context(app, conversation), {"path": "bad.py"})
        assert "Найдены ошибки" in bad.summary
        assert bad.payload is not None and bad.payload["ok"] is False
        assert bad.payload["diagnostics"][0]["line"] >= 1

        broken = await HANDLERS["code_diagnostics"](
            _context(app, conversation), {"path": "broken.json"}
        )
        assert "Найдены ошибки" in broken.summary

        unknown = await HANDLERS["code_diagnostics"](
            _context(app, conversation), {"path": "README.md"}
        )
        assert "не поддерживается" in unknown.summary
    finally:
        cleanup_workspace(workspace)
