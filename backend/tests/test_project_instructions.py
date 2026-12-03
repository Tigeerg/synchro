"""Project instruction files: AGENTS.md discovery (Stage 6.3)."""

from __future__ import annotations

import uuid

import pytest

from app.models.chat import Conversation
from app.models.project import Project
from app.models.user import User
from app.services.chat import build_project_rules_context
from app.services.file_versions import _BytesStream
from app.services.workspace import create_file


@pytest.fixture
async def pctx(app, owner):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Docs", instructions="Общее правило.")
        session.add(project)
        await session.flush()
        conversation = Conversation(user_id=user.id, model="test-model", project_id=project.id)
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        yield session, user, project, conversation


async def _upload(session, user, project, settings, path: str, text: str) -> None:
    name = path.rsplit("/", 1)[-1]
    folder = path.rsplit("/", 1)[0] if "/" in path else None
    row = await create_file(
        session, user, project, settings, _BytesStream(b"data"), name, "text/markdown", folder
    )
    row.extracted_text = text
    await session.commit()


async def test_discovered_agents_md_is_added(app, pctx) -> None:
    session, user, project, conversation = pctx
    await _upload(session, user, project, app.state.settings, "AGENTS.md", "Пиши тесты.")
    await _upload(session, user, project, app.state.settings, "docs/AGENTS.md", "Правило папки.")

    block = await build_project_rules_context(session, conversation, app.state.settings)
    assert "Общее правило." in block
    assert "Пиши тесты." in block
    assert "[корень проекта]" in block
    assert "[область: docs]" in block
    assert "Правило папки." in block


async def test_no_instruction_files_yields_only_project_rules(app, pctx) -> None:
    session, user, project, conversation = pctx
    await _upload(session, user, project, app.state.settings, "README.md", "just docs")

    block = await build_project_rules_context(session, conversation, app.state.settings)
    assert block
    assert "Общее правило." in block
    assert "just docs" not in block


async def test_empty_rules_without_project_instructions(app, pctx) -> None:
    session, user, project, conversation = pctx
    project.instructions = None
    await session.commit()

    block = await build_project_rules_context(session, conversation, app.state.settings)
    assert block == ""


async def test_budget_is_respected(app, pctx) -> None:
    session, user, project, conversation = pctx
    app.state.settings.project_rules_chars = 40
    await _upload(session, user, project, app.state.settings, "AGENTS.md", "X" * 400)

    block = await build_project_rules_context(session, conversation, app.state.settings)
    assert len(block) <= 40
