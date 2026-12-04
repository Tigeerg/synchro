"""Idempotent seed for the project-workspace test project (A4).

Run from backend/:  ``python -m app.seed_workspace --email you@example.com``

The seed only creates what is missing: a repeated run never duplicates the
project, its work items or the owner membership, and never overwrites the user's
edits. Materials are NOT imported — the owner works with the project's existing
files (add them through the project files UI).
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.project_work_item import ProjectWorkItem
from app.models.user import User
from app.services import project_workspace as ws
from app.services.errors import NotFoundError

logger = logging.getLogger(__name__)

SEED_PROJECT_NAME = "Переработка документации Synchro"
SEED_GOAL = (
    "Одно основное понятное руководство; технические приложения по ссылкам; "
    "архив заменённых материалов вместо одного бесконечного файла."
)
SEED_AGENTS = ["curator", "documentalist", "designer", "reviewer", "researcher"]

# title, assignee (agent key or None = owner human), reviewer (agent key or None),
# dependencies (titles that must be accepted first).
SEED_STEPS: list[tuple[str, str | None, str | None, list[str]]] = [
    ("Инвентаризация документов и повторов", "researcher", "curator", []),
    (
        "Предложение новой структуры",
        "curator",
        "reviewer",
        ["Инвентаризация документов и повторов"],
    ),
    ("Согласование структуры владельцем", None, None, ["Предложение новой структуры"]),
    (
        "Переработка одного выбранного раздела",
        "documentalist",
        "reviewer",
        ["Согласование структуры владельцем"],
    ),
    ("Добавление схем", "designer", "reviewer", ["Переработка одного выбранного раздела"]),
    ("Независимая проверка", "reviewer", "reviewer", ["Добавление схем"]),
    ("Приёмка владельцем", None, None, ["Независимая проверка"]),
    (
        "Распространение подхода на остальные разделы",
        "curator",
        "reviewer",
        ["Приёмка владельцем"],
    ),
]

_SEED_STEP_GOALS = {
    "Инвентаризация документов и повторов": "Список документов, дублей и противоречий.",
    "Предложение новой структуры": "Черновик структуры руководства и приложений.",
    "Согласование структуры владельцем": "Утверждённая структура (решает владелец).",
    "Переработка одного выбранного раздела": "Переработанный раздел в «Результатах».",
    "Добавление схем": "Объясняющие схемы к разделу.",
    "Независимая проверка": "Отчёт проверки: полнота и непротиворечивость.",
    "Приёмка владельцем": "Принятый результат (решает владелец).",
    "Распространение подхода на остальные разделы": "Тот же подход на остальных разделах.",
}


async def _resolve_user(session: AsyncSession, email: str | None) -> User:
    if email:
        user = await session.scalar(select(User).where(User.email == email))
        if user is None:
            raise NotFoundError(f"user not found: {email}")
        return user
    user = await session.scalar(select(User).order_by(User.created_at.asc()).limit(1))
    if user is None:
        raise NotFoundError("no users exist yet; register one first")
    return user


async def ensure_test_project(session: AsyncSession, *, email: str | None = None) -> Project:
    """Create/reuse the test project with its proposed plan. Returns the project."""
    user = await _resolve_user(session, email)
    project = await session.scalar(
        select(Project).where(
            Project.user_id == user.id,
            Project.name == SEED_PROJECT_NAME,
        )
    )
    if project is None:
        project = Project(
            user_id=user.id,
            name=SEED_PROJECT_NAME,
            goal=SEED_GOAL,
            description="Приводим документацию к единой структуре и стилю без потери истории.",
            mode="files",
            agent_keys=list(SEED_AGENTS),
            default_agent_key="curator",
            agent_models={},
        )
        session.add(project)
        await session.commit()
        await session.refresh(project)
        logger.info("seeded project %s", project.id)

    await ws.ensure_owner_member(session, project)
    await session.commit()

    existing = list(
        await session.scalars(
            select(ProjectWorkItem).where(ProjectWorkItem.project_id == project.id)
        )
    )
    by_title = {item.title: item for item in existing}
    for index, (title, assignee, reviewer, deps) in enumerate(SEED_STEPS):
        if title in by_title:
            continue
        dependency_ids = [str(by_title[dep].id) for dep in deps if dep in by_title]
        item = ProjectWorkItem(
            project_id=project.id,
            user_id=user.id,
            created_by="assistant",
            title=title,
            goal=_SEED_STEP_GOALS.get(title),
            expected_result=_SEED_STEP_GOALS.get(title),
            status="proposed",
            hold="none",
            assignee_kind="agent" if assignee else "human",
            assignee_ref=assignee or str(user.id),
            reviewer_kind="agent" if reviewer else None,
            reviewer_ref=reviewer,
            position=index,
            dependencies=dependency_ids,
        )
        session.add(item)
        await session.flush()
        by_title[title] = item
    await session.commit()
    return project
