"""Repo map for code-mode chats: bounded path + symbol index."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.models.project import Project
from app.models.user import User
from app.services.repo_map import (
    REPO_MAP_HEADER,
    build_repo_map,
    build_repo_map_context,
    extract_symbols,
)
from app.skills.handlers import HANDLERS, SkillContext


def test_extract_symbols_supports_python_typescript_and_sql() -> None:
    assert extract_symbols("a.py", "class Foo:\n    pass\nasync def bar():\n    pass\n") == [
        "Foo",
        "bar",
    ]
    assert extract_symbols(
        "a.ts", "export function run() {}\nexport interface User {}\nconst x = 1;\n"
    ) == ["run", "User", "x"]
    assert extract_symbols("schema.sql", "CREATE TABLE users (\n  id int\n);\n") == ["users"]
    assert extract_symbols("Main.java", "public class Main {\n}\n") == ["Main"]
    assert extract_symbols("README.md", "# Title\n") == []


async def _make_project(app, owner, mode: str = "code"):
    async with app.state.db.session_factory() as session:
        user = await session.get(User, uuid.UUID(owner["user"]["id"]))
        assert user is not None
        project = Project(user_id=user.id, name="Code project", mode=mode)
        session.add(project)
        await session.commit()
        return user.id, project.id


async def _write(app, user_id: uuid.UUID, project_id: uuid.UUID, path: str, text: str) -> None:
    from app.services.attachments import get_or_create_attachments_project
    from app.services.file_versions import _BytesStream
    from app.services.workspace import create_file

    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        project = await session.get(Project, project_id)
        assert project is not None
        hidden = await get_or_create_attachments_project(session, app.state.settings, user)
        name = path.rsplit("/", 1)[-1]
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        await create_file(
            session,
            user,
            project,
            app.state.settings,
            _BytesStream(text.encode("utf-8")),
            name,
            "text/plain",
            folder,
        )
        await session.commit()
        _ = hidden


async def test_repo_map_lists_code_files_with_symbols(app, owner) -> None:
    user_id, project_id = await _make_project(app, owner)
    await _write(app, user_id, project_id, "app/main.py", "def start():\n    return 1\n")
    await _write(app, user_id, project_id, "src/util.ts", "export function helper() {}\n")
    await _write(app, user_id, project_id, "notes.txt", "plain notes are skipped\n")

    async with app.state.db.session_factory() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        text = await build_repo_map(session, app.state.settings, project, max_chars=2000)
        small = await build_repo_map(session, app.state.settings, project, max_chars=60)
    assert "app/main.py" in text
    assert "start" in text
    assert "src/util.ts" in text
    assert "helper" in text
    assert "notes.txt" not in text
    assert len(small) <= 60


async def test_repo_map_context_only_for_code_mode_projects(app, owner) -> None:
    user_id, project_id = await _make_project(app, owner)
    await _write(app, user_id, project_id, "main.py", "class Engine:\n    pass\n")
    conversation = SimpleNamespace(project_id=project_id, user_id=user_id)

    async with app.state.db.session_factory() as session:
        text = await build_repo_map_context(session, app.state.settings, conversation)
        assert "main.py" in text and "Engine" in text

        awaiting = SimpleNamespace(project_id=None, user_id=user_id)
        assert await build_repo_map_context(session, app.state.settings, awaiting) == ""

        foreign = SimpleNamespace(project_id=project_id, user_id=uuid.uuid4())
        assert await build_repo_map_context(session, app.state.settings, foreign) == ""

        project = await session.get(Project, project_id)
        assert project is not None
        project.mode = "files"
        await session.commit()
        assert await build_repo_map_context(session, app.state.settings, conversation) == ""


async def test_repo_map_ranks_relevant_files_first(app, owner) -> None:
    user_id, project_id = await _make_project(app, owner)
    await _write(app, user_id, project_id, "app/main.py", "def start():\n    return 1\n")
    await _write(
        app,
        user_id,
        project_id,
        "src/pricing.py",
        "def format_price(value):\n    return f'{value:.2f}'\n",
    )
    async with app.state.db.session_factory() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        full = await build_repo_map(
            session,
            app.state.settings,
            project,
            max_chars=2000,
            query="Поправь format_price в прайсе",
        )
        tight = await build_repo_map(
            session,
            app.state.settings,
            project,
            max_chars=len(REPO_MAP_HEADER) + 140,
            query="Поправь format_price в прайсе",
        )
        fallback = await build_repo_map(
            session, app.state.settings, project, max_chars=2000, query="def start"
        )
    assert full.index("src/pricing.py") < full.index("app/main.py")
    assert "src/pricing.py" in tight and "app/main.py" not in tight
    assert fallback.index("app/main.py") < fallback.index("src/pricing.py")


async def test_read_file_falls_back_to_project_file(app, owner) -> None:
    user_id, project_id = await _make_project(app, owner)
    await _write(app, user_id, project_id, "main.py", "def run():\n    return 42\n")
    async with app.state.db.session_factory() as session:
        user = await session.get(User, user_id)
        assert user is not None
        conversation = SimpleNamespace(id=uuid.uuid4(), project_id=project_id)
        context = SkillContext(
            session=session,
            user=user,
            conversation=conversation,
            settings=app.state.settings,
        )
        result = await HANDLERS["read_file"](context, {"path": "main.py"})
    assert result.payload is not None
    assert result.payload.get("source") == "project"
    assert "def run()" in str(result.payload.get("content"))
