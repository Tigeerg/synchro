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
