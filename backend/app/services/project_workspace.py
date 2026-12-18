"""Project workspace: work items, overview, materials, team, suggestions (A2).

Single home for the business logic behind docs/06-contracts/project-workspace-design.md.
Reuses catalog roles, project files/versions, agent runs and confirmations instead
of rebuilding them.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_agent
from app.core.config import Settings
from app.models.agent_execution import AgentQueueItem, AgentRun
from app.models.chat import Conversation
from app.models.file_version import WorkspaceFileVersion
from app.models.project import Project
from app.models.project_work_item import (
    ASSIGNEE_KINDS,
    MATERIAL_KINDS,
    MEMBER_ROLES,
    SUGGESTION_KINDS,
    SUGGESTION_STATUSES,
    WORK_ITEM_HOLDS,
    WORK_ITEM_STATUSES,
    ProjectMember,
    ProjectSuggestion,
    ProjectWorkItem,
    ProjectWorkItemEvent,
    ProjectWorkItemMaterial,
)
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.project_workspace import (
    MaterialContextRead,
    MaterialRead,
    MaterialsRead,
    OverviewNow,
    OverviewRead,
    SuggestionAccept,
    SuggestionCreate,
    TeamCardRead,
    TeamCardUpdate,
    TeamRead,
    WorkItemCreate,
    WorkItemDetail,
    WorkItemEventRead,
    WorkItemMaterialInput,
    WorkItemMaterialRead,
    WorkItemRead,
    WorkItemUpdate,
)
from app.services import agent_queue
from app.services.errors import NotFoundError, ValidationError
from app.services.workspace import current_version_condition
from app.skills.registry import get_skill

logger = logging.getLogger(__name__)

# Allowed status transitions (docs §2). Completion by the model never reaches
# `accepted`: only the owner's explicit accept does (A3 wires the run hand-off).
_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"ready"},
    "ready": {"in_progress", "proposed"},
    "in_progress": {"review", "ready", "accepted"},
    "review": {"accepted", "ready", "in_progress"},
    "accepted": {"ready"},
}
_ACTIVE_STATUSES = ("in_progress", "review")


def enabled(settings: Settings | None) -> bool:
    return bool(settings is not None and settings.project_workspace_enabled)


def _now() -> datetime:
    return datetime.now(UTC)


def _validate_choice(value: str | None, allowed: tuple[str, ...], field: str) -> None:
    if value is not None and value not in allowed:
        raise ValidationError(f"invalid {field}")


def _validate_assignee(kind: str | None, ref: str | None, field: str) -> None:
    if kind is None and ref is None:
        return
    if kind not in ASSIGNEE_KINDS or not ref:
        raise ValidationError(f"{field} requires kind (agent|human) and ref")
    if kind == "agent" and get_agent(ref) is None:
        raise ValidationError(f"unknown agent role: {ref}")


async def _add_event(
    session: AsyncSession,
    item: ProjectWorkItem,
    user_id: uuid.UUID,
    kind: str,
    message: str | None = None,
    data: dict | None = None,
) -> None:
    session.add(
        ProjectWorkItemEvent(
            item_id=item.id, user_id=user_id, kind=kind, message=message, data=data
        )
    )


async def _materials(session: AsyncSession, item_id: uuid.UUID) -> list[WorkItemMaterialRead]:
    rows = (
        await session.execute(
            select(ProjectWorkItemMaterial, WorkspaceFile)
            .join(WorkspaceFile, WorkspaceFile.id == ProjectWorkItemMaterial.file_id)
            .where(
                ProjectWorkItemMaterial.item_id == item_id,
                current_version_condition(),
            )
            .order_by(WorkspaceFile.path)
        )
    ).all()
    return [
        WorkItemMaterialRead(
            file_id=file_row.id,
            name=file_row.name,
            path=file_row.path,
            role=link.role,
            material_kind=file_row.material_kind,
        )
        for link, file_row in rows
    ]


async def _to_read(session: AsyncSession, item: ProjectWorkItem) -> WorkItemRead:
    data = WorkItemRead.model_validate(item)
    data.conversation_id = None
    if item.run_id is not None:
        data.conversation_id = await session.scalar(
            select(AgentRun.conversation_id)
            .join(Conversation, Conversation.id == AgentRun.conversation_id)
            .where(
                AgentRun.id == item.run_id,
                AgentRun.user_id == item.user_id,
                Conversation.user_id == item.user_id,
                Conversation.project_id == item.project_id,
            )
        )
    data.materials = await _materials(session, item.id)
    return data


async def list_work_items(
    session: AsyncSession,
    project: Project,
    *,
    status: str | None = None,
    hold: str | None = None,
) -> list[WorkItemRead]:
    stmt = select(ProjectWorkItem).where(
        ProjectWorkItem.project_id == project.id,
        ProjectWorkItem.user_id == project.user_id,
    )
    if status is not None:
        stmt = stmt.where(ProjectWorkItem.status == status)
    if hold is not None:
        stmt = stmt.where(ProjectWorkItem.hold == hold)
    stmt = stmt.order_by(ProjectWorkItem.position.asc(), ProjectWorkItem.created_at.asc())
    items = list(await session.scalars(stmt))
    return [await _to_read(session, item) for item in items]


async def get_owned_item(
    session: AsyncSession, project: Project, item_id: uuid.UUID
) -> ProjectWorkItem:
    item = await session.scalar(
        select(ProjectWorkItem).where(
            ProjectWorkItem.id == item_id,
            ProjectWorkItem.project_id == project.id,
            ProjectWorkItem.user_id == project.user_id,
        )
    )
    if item is None:
        raise NotFoundError("work item not found")
    return item


async def get_item_detail(
    session: AsyncSession, project: Project, item_id: uuid.UUID
) -> WorkItemDetail:
    item = await get_owned_item(session, project, item_id)
    base = await _to_read(session, item)
    events = list(
        await session.scalars(
            select(ProjectWorkItemEvent)
            .where(ProjectWorkItemEvent.item_id == item.id)
            .order_by(ProjectWorkItemEvent.created_at.asc())
        )
    )
    detail = WorkItemDetail(**base.model_dump())
    detail.events = [WorkItemEventRead.model_validate(event) for event in events]
    return detail


async def _link_materials(
    session: AsyncSession,
    project: Project,
    item: ProjectWorkItem,
    materials: list,
) -> None:
    for entry in materials:
        file_row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.id == entry.file_id,
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.user_id == project.user_id,
                current_version_condition(),
            )
        )
        if file_row is None:
            raise ValidationError("material file not found in this project")
        exists = await session.scalar(
            select(ProjectWorkItemMaterial).where(
                ProjectWorkItemMaterial.item_id == item.id,
                ProjectWorkItemMaterial.file_id == entry.file_id,
                ProjectWorkItemMaterial.role == entry.role,
            )
        )
        if exists is None:
            session.add(
                ProjectWorkItemMaterial(
                    item_id=item.id,
                    file_id=entry.file_id,
                    user_id=project.user_id,
                    role=entry.role,
                )
            )


async def create_work_item(
    session: AsyncSession,
    user: User,
    project: Project,
    payload: WorkItemCreate,
    *,
    created_by: str = "user",
) -> WorkItemRead:
    _validate_choice(payload.status, WORK_ITEM_STATUSES, "status")
    _validate_assignee(payload.assignee_kind, payload.assignee_ref, "assignee")
    _validate_assignee(payload.reviewer_kind, payload.reviewer_ref, "reviewer")
    await _validate_dependencies(session, project, payload.dependencies)
    position = payload.position
    if position is None:
        position = (
            await session.scalar(
                select(func.coalesce(func.max(ProjectWorkItem.position), -1)).where(
                    ProjectWorkItem.project_id == project.id,
                    ProjectWorkItem.user_id == project.user_id,
                )
            )
        ) + 1
    item = ProjectWorkItem(
        project_id=project.id,
        user_id=user.id,
        created_by=created_by,
        title=payload.title,
        goal=payload.goal,
        expected_result=payload.expected_result,
        status=payload.status,
        priority=payload.priority,
        assignee_kind=payload.assignee_kind,
        assignee_ref=payload.assignee_ref,
        reviewer_kind=payload.reviewer_kind,
        reviewer_ref=payload.reviewer_ref,
        position=position,
        dependencies=[str(dep) for dep in payload.dependencies],
    )
    session.add(item)
    await session.flush()
    await _link_materials(session, project, item, payload.materials)
    await _add_event(session, item, user.id, "created", item.title)
    await session.commit()
    await session.refresh(item)
    return await _to_read(session, item)


async def _validate_dependencies(
    session: AsyncSession,
    project: Project,
    dependencies: list[uuid.UUID],
    item_id: uuid.UUID | None = None,
) -> None:
    rows = list(
        await session.scalars(
            select(ProjectWorkItem).where(
                ProjectWorkItem.project_id == project.id,
                ProjectWorkItem.user_id == project.user_id,
            )
        )
    )
    graph = {str(row.id): list(row.dependencies or []) for row in rows}
    deps = [str(dep) for dep in dependencies]
    if any(dep not in graph for dep in deps):
        raise ValidationError("dependencies must belong to this project")
    if item_id is None:
        return
    target = str(item_id)
    graph[target] = deps
    pending = list(deps)
    visited: set[str] = set()
    while pending:
        node = pending.pop()
        if node == target:
            raise ValidationError("dependencies must not contain self references or cycles")
        if node not in visited:
            visited.add(node)
            pending.extend(graph.get(node, []))


async def update_work_item(
    session: AsyncSession,
    user: User,
    project: Project,
    item_id: uuid.UUID,
    payload: WorkItemUpdate,
) -> WorkItemRead:
    item = await get_owned_item(session, project, item_id)
    # `exclude_unset` distinguishes "not sent" from an explicit null, so fields
    # can be cleared (goal, expected_result, assignee, reviewer).
    data = payload.model_dump(exclude_unset=True)
    if payload.dependencies is not None:
        await _validate_dependencies(session, project, payload.dependencies, item.id)
    _validate_choice(payload.status, WORK_ITEM_STATUSES, "status")
    _validate_choice(payload.hold, WORK_ITEM_HOLDS, "hold")
    if "assignee_kind" in data or "assignee_ref" in data:
        _validate_assignee(
            data.get("assignee_kind", item.assignee_kind),
            data.get("assignee_ref", item.assignee_ref),
            "assignee",
        )
    if "reviewer_kind" in data or "reviewer_ref" in data:
        _validate_assignee(
            data.get("reviewer_kind", item.reviewer_kind),
            data.get("reviewer_ref", item.reviewer_ref),
            "reviewer",
        )
    if payload.status is not None and payload.status != item.status:
        if payload.status not in _TRANSITIONS.get(item.status, set()):
            raise ValidationError(f"cannot move from {item.status} to {payload.status}")
        await _add_event(
            session,
            item,
            user.id,
            "status_changed",
            data={"from": item.status, "to": payload.status},
        )
        if payload.status == "accepted":
            await _add_event(session, item, user.id, "accepted")
        item.status = payload.status
    if "title" in data and data["title"] is not None:
        item.title = data["title"]
    if "goal" in data:
        item.goal = data["goal"]
    if "expected_result" in data:
        item.expected_result = data["expected_result"]
    if "hold" in data and data["hold"] is not None:
        item.hold = data["hold"]
    if "assignee_kind" in data:
        item.assignee_kind = data["assignee_kind"]
    if "assignee_ref" in data:
        item.assignee_ref = data["assignee_ref"]
    if "reviewer_kind" in data:
        item.reviewer_kind = data["reviewer_kind"]
    if "reviewer_ref" in data:
        item.reviewer_ref = data["reviewer_ref"]
    if "position" in data and data["position"] is not None:
        item.position = data["position"]
    if payload.priority is not None:
        item.priority = payload.priority
    if "dependencies" in data and data["dependencies"] is not None:
        item.dependencies = [str(dep) for dep in data["dependencies"]]
    if "result_summary" in data:
        item.result_summary = data["result_summary"]
    if "materials" in data and data["materials"] is not None:
        # Replace the item's material links with the provided set.
        existing = list(
            await session.scalars(
                select(ProjectWorkItemMaterial).where(ProjectWorkItemMaterial.item_id == item.id)
            )
        )
        for link in existing:
            await session.delete(link)
        await session.flush()
        await _link_materials(
            session, project, item, [WorkItemMaterialInput(**entry) for entry in data["materials"]]
        )
    await session.commit()
    await session.refresh(item)
    return await _to_read(session, item)


async def delete_work_item(session: AsyncSession, project: Project, item_id: uuid.UUID) -> None:
    item = await get_owned_item(session, project, item_id)
    if item.status not in ("proposed", "accepted") and item.hold != "cancelled":
        raise ValidationError("only proposed/accepted/cancelled items can be deleted")
    dependencies = await session.scalars(
        select(ProjectWorkItem.dependencies).where(
            ProjectWorkItem.project_id == project.id,
            ProjectWorkItem.user_id == project.user_id,
            ProjectWorkItem.id != item.id,
        )
    )
    if any(str(item.id) in (refs or []) for refs in dependencies):
        raise ValidationError(
            "cannot delete a work item referenced in dependencies; "
            "update the dependent work items first"
        )
    await session.delete(item)
    await session.commit()


async def accept_work_item(
    session: AsyncSession, user: User, project: Project, item_id: uuid.UUID
) -> WorkItemRead:
    item = await get_owned_item(session, project, item_id)
    if item.status not in ("review", "in_progress", "ready"):
        raise ValidationError("nothing to accept in the current status")
    previous = item.status
    item.status = "accepted"
    item.hold = "none"
    await _add_event(session, item, user.id, "accepted", data={"from": previous, "to": "accepted"})
    await session.commit()
    await session.refresh(item)
    return await _to_read(session, item)


async def request_changes(
    session: AsyncSession,
    user: User,
    project: Project,
    item_id: uuid.UUID,
    notes: str,
    to_status: str = "ready",
) -> WorkItemRead:
    item = await get_owned_item(session, project, item_id)
    if item.status != "review":
        raise ValidationError("changes can only be requested while under review")
    if to_status not in ("ready", "in_progress"):
        raise ValidationError("to_status must be ready or in_progress")
    previous = item.status
    item.status = to_status
    await _add_event(
        session,
        item,
        user.id,
        "changes_requested",
        message=notes,
        data={"from": previous, "to": to_status},
    )
    await session.commit()
    await session.refresh(item)
    return await _to_read(session, item)


def _overview_now(item: ProjectWorkItem) -> OverviewNow:
    return OverviewNow(id=item.id, title=item.title, status=item.status)


async def overview(session: AsyncSession, project: Project) -> OverviewRead:
    items = list(
        await session.scalars(
            select(ProjectWorkItem)
            .where(
                ProjectWorkItem.project_id == project.id,
                ProjectWorkItem.user_id == project.user_id,
            )
            .order_by(ProjectWorkItem.position.asc(), ProjectWorkItem.created_at.asc())
        )
    )
    by_id = {item.id: item for item in items}
    accepted_ids = {item.id for item in items if item.status == "accepted"}

    def deps_done(item: ProjectWorkItem) -> bool:
        return all(
            (uuid.UUID(str(dep)) in accepted_ids) for dep in (item.dependencies or []) if str(dep)
        )

    now = [_overview_now(i) for i in items if i.status in _ACTIVE_STATUSES and i.hold == "none"]
    next_items = [
        _overview_now(i) for i in items if i.status == "ready" and i.hold == "none" and deps_done(i)
    ]
    needs = [
        _overview_now(i)
        for i in items
        if i.hold == "waiting_user" or (i.status == "proposed" and i.hold == "none")
    ]
    blocked = [
        _overview_now(i)
        for i in items
        if i.hold in ("blocked", "error")
        or (i.status == "ready" and i.hold == "none" and not deps_done(i))
    ]

    accepted_count = len(accepted_ids)
    total = len(items)
    stage = min(accepted_count + 1, total) if total else 0

    event_rows: list[ProjectWorkItemEvent] = []
    if by_id:
        event_rows = list(
            await session.scalars(
                select(ProjectWorkItemEvent)
                .where(
                    ProjectWorkItemEvent.item_id.in_(list(by_id)),
                    ProjectWorkItemEvent.kind.in_(
                        ("accepted", "changes_requested", "status_changed")
                    ),
                )
                .order_by(ProjectWorkItemEvent.created_at.desc())
                .limit(5)
            )
        )
    last_decisions = [
        e.message or f"{by_id[e.item_id].title if e.item_id in by_id else ''}: {e.kind}"
        for e in event_rows
    ]
    last_results = [(i.result_summary or i.title) for i in items if i.status == "accepted"][-3:]
    return OverviewRead(
        goal=project.goal,
        description=project.description,
        now=now,
        next=next_items,
        needs_decision=needs,
        blocked=blocked,
        stage=stage,
        total=total,
        last_decisions=last_decisions,
        last_results=last_results,
    )


async def team(session: AsyncSession, project: Project) -> TeamRead:
    # Keep the owner's membership row in sync (project_members is the seam for
    # future human participants; the owner is always a member).
    await ensure_owner_member(session, project)
    await session.commit()
    cards: list[TeamCardRead] = []
    items = list(
        await session.scalars(
            select(ProjectWorkItem).where(
                ProjectWorkItem.project_id == project.id,
                ProjectWorkItem.user_id == project.user_id,
            )
        )
    )
    keys = list(project.agent_keys or [])
    config = project.workspace_team_config or {}
    for key in keys:
        profile = get_agent(key)
        if profile is None:
            continue
        active = sum(
            1
            for i in items
            if i.assignee_ref == key
            and (i.status in _ACTIVE_STATUSES or i.hold in ("waiting_user", "blocked"))
        )
        configured = config.get(key, {})
        assigned = [i for i in items if i.assignee_kind == "agent" and i.assignee_ref == key]
        reviews = next(
            (
                "owner" if i.assignee_kind == "human" else i.assignee_ref
                for i in items
                if i.reviewer_kind == "agent"
                and i.reviewer_ref == key
                and (i.assignee_ref in keys or i.assignee_kind == "human")
            ),
            None,
        )
        handoff = next(
            (
                "owner" if i.reviewer_kind == "human" else i.reviewer_ref
                for i in assigned
                if i.reviewer_ref in keys or i.reviewer_kind == "human"
            ),
            None,
        )
        cards.append(
            TeamCardRead(
                kind="agent",
                ref=key,
                name=profile.name,
                project_title=configured.get("project_title"),
                reports_to=configured.get("reports_to"),
                project_skills=configured.get("project_skills", []),
                responsibility=configured.get("responsibility")
                or ("; ".join(i.title for i in assigned[:3]) if assigned else profile.description),
                model=(project.agent_models or {}).get(key),
                skills=list(profile.skills),
                hands_off_to=configured.get("hands_off_to", handoff),
                reviews=configured.get("reviews", reviews),
                active_items=active,
                state="working" if active else "idle",
            )
        )
    owner = await session.get(User, project.user_id)
    if owner is not None:
        cards.append(
            TeamCardRead(
                kind="human",
                ref=str(owner.id),
                name=owner.display_name or owner.email,
                responsibility="утверждает структуру и принимает результат",
                model=None,
                skills=[],
                hands_off_to=None,
                reviews=next((i.title for i in items if i.status == "review"), None),
                active_items=sum(1 for i in items if i.hold == "waiting_user"),
                state="idle",
            )
        )
    return TeamRead(members=cards, human_invites_available=False)


async def update_team_card(
    session: AsyncSession,
    project: Project,
    agent_ref: str,
    payload: TeamCardUpdate,
) -> TeamCardRead:
    profile = get_agent(agent_ref)
    if agent_ref not in (project.agent_keys or []) or profile is None:
        raise NotFoundError("project agent not found")
    data = payload.model_dump(exclude_unset=True)
    members = set(project.agent_keys or []) | {"owner"}
    for field in ("reports_to", "hands_off_to", "reviews"):
        ref = data.get(field)
        if ref is not None and (ref not in members or ref == agent_ref):
            raise ValidationError(f"invalid {field} project member reference")
    if any(
        key not in profile.skills or get_skill(key) is None
        for key in data.get("project_skills", [])
    ):
        raise ValidationError("project skills must be permitted catalog skills of this role")
    config = dict(project.workspace_team_config or {})
    config[agent_ref] = {**config.get(agent_ref, {}), **data}
    for key in project.agent_keys or []:
        visited: set[str] = set()
        current: str | None = key
        while current is not None and current != "owner":
            if current in visited:
                raise ValidationError("reports_to must not contain cycles")
            visited.add(current)
            current = config.get(current, {}).get("reports_to")
    project.workspace_team_config = config
    await session.commit()
    return next(card for card in (await team(session, project)).members if card.ref == agent_ref)


async def materials(session: AsyncSession, project: Project) -> MaterialsRead:
    rows = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.user_id == project.user_id,
                WorkspaceFile.name != ".keep",
                current_version_condition(),
            )
            .order_by(WorkspaceFile.path.asc())
        )
    )
    result = MaterialsRead()
    folders: set[str] = set()
    for row in rows:
        read = MaterialRead.model_validate(row)
        getattr(result, read.material_kind, result.source).append(read)
        parts = row.path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            folders.add("/".join(parts[:index]))
    result.toc = sorted(folders)
    return result


async def material_context(
    session: AsyncSession, project: Project, file_id: uuid.UUID
) -> MaterialContextRead:
    file_row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.project_id == project.id,
            WorkspaceFile.user_id == project.user_id,
        )
    )
    if file_row is None:
        raise NotFoundError("file not found")
    links = list(
        await session.scalars(
            select(ProjectWorkItemMaterial).where(ProjectWorkItemMaterial.file_id == file_id)
        )
    )
    item_ids = {link.item_id for link in links}
    items = (
        list(
            await session.scalars(
                select(ProjectWorkItem).where(ProjectWorkItem.id.in_(list(item_ids)))
            )
        )
        if item_ids
        else []
    )
    used_in = [_overview_now(i) for i in items]
    replaces: list[str] = []
    if any(link.role == "output" for link in links):
        source_files = (
            await session.execute(
                select(WorkspaceFile.path)
                .join(ProjectWorkItemMaterial, ProjectWorkItemMaterial.file_id == WorkspaceFile.id)
                .where(
                    ProjectWorkItemMaterial.item_id.in_(list(item_ids)),
                    ProjectWorkItemMaterial.role.in_(("source", "input")),
                    WorkspaceFile.id != file_id,
                    current_version_condition(),
                )
            )
        ).all()
        replaces = sorted({row[0] for row in source_files})
    versions = await session.scalar(
        select(func.count(WorkspaceFileVersion.id)).where(WorkspaceFileVersion.file_id == file_id)
    )
    return MaterialContextRead(
        file_id=file_id, used_in=used_in, replaces=replaces, versions=int(versions or 0)
    )


async def set_material_kind(
    session: AsyncSession, project: Project, file_id: uuid.UUID, kind: str
) -> WorkspaceFile:
    _validate_choice(kind, MATERIAL_KINDS, "material_kind")
    row = await session.scalar(
        select(WorkspaceFile).where(
            WorkspaceFile.id == file_id,
            WorkspaceFile.project_id == project.id,
            WorkspaceFile.user_id == project.user_id,
        )
    )
    if row is None:
        raise NotFoundError("file not found")
    row.material_kind = kind
    await session.commit()
    await session.refresh(row)
    return row


# --- chat suggestions (inbox) -------------------------------------------------


async def create_suggestion(
    session: AsyncSession,
    user: User,
    project: Project,
    payload: SuggestionCreate,
) -> ProjectSuggestion:
    _validate_choice(payload.kind, SUGGESTION_KINDS, "kind")
    if payload.conversation_id is not None:
        conversation = await session.get(Conversation, payload.conversation_id)
        if conversation is None or conversation.project_id != project.id:
            raise ValidationError("conversation does not belong to this project")
    row = ProjectSuggestion(
        project_id=project.id,
        user_id=user.id,
        conversation_id=payload.conversation_id,
        kind=payload.kind,
        content=payload.content,
        status="open",
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def list_suggestions(
    session: AsyncSession, project: Project, *, status: str | None = "open"
) -> list[ProjectSuggestion]:
    stmt = select(ProjectSuggestion).where(
        ProjectSuggestion.project_id == project.id,
        ProjectSuggestion.user_id == project.user_id,
    )
    if status is not None:
        _validate_choice(status, SUGGESTION_STATUSES, "status")
        stmt = stmt.where(ProjectSuggestion.status == status)
    return list(await session.scalars(stmt.order_by(ProjectSuggestion.created_at.desc())))


async def accept_suggestion(
    session: AsyncSession,
    user: User,
    project: Project,
    suggestion_id: uuid.UUID,
    payload: SuggestionAccept,
) -> ProjectSuggestion:
    row = await session.scalar(
        select(ProjectSuggestion).where(
            ProjectSuggestion.id == suggestion_id,
            ProjectSuggestion.project_id == project.id,
            ProjectSuggestion.user_id == project.user_id,
        )
    )
    if row is None:
        raise NotFoundError("suggestion not found")
    if payload.create_item:
        await create_work_item(
            session,
            user,
            project,
            WorkItemCreate(title=row.content[:200], goal=row.content, status="proposed"),
            created_by="user",
        )
    row.status = "accepted"
    await session.commit()
    await session.refresh(row)
    return row


async def dismiss_suggestion(
    session: AsyncSession, user: User, project: Project, suggestion_id: uuid.UUID
) -> None:
    row = await session.scalar(
        select(ProjectSuggestion).where(
            ProjectSuggestion.id == suggestion_id,
            ProjectSuggestion.project_id == project.id,
            ProjectSuggestion.user_id == project.user_id,
        )
    )
    if row is None:
        raise NotFoundError("suggestion not found")
    row.status = "dismissed"
    await session.commit()


# --- members (minimal now) ----------------------------------------------------


async def ensure_owner_member(session: AsyncSession, project: Project) -> ProjectMember | None:
    existing = await session.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == project.user_id,
        )
    )
    if existing is not None:
        return existing
    member = ProjectMember(
        project_id=project.id, user_id=project.user_id, role="owner", created_by=None
    )
    session.add(member)
    return member


def valid_member_role(role: str) -> bool:
    return role in MEMBER_ROLES


# --- work item execution (A3) -------------------------------------------------


def _task_prompt(item: ProjectWorkItem) -> str:
    lines = [f"Поручение проекта: {item.title}"]
    if item.goal:
        lines.append(f"Цель: {item.goal}")
    if item.expected_result:
        lines.append(f"Ожидаемый результат: {item.expected_result}")
    lines.append(
        "Выполни поручение по существу. Если результат — документ или схема, "
        "сохрани его файлом в проекте. Ответь коротко: результат, что изменилось, "
        "следующий шаг, нужно ли решение владельца."
    )
    return "\n".join(lines)


async def _ensure_task_conversation(
    session: AsyncSession,
    user: User,
    project: Project,
    item: ProjectWorkItem,
    settings: Settings,
) -> Conversation:
    if item.conversation_id is not None:
        existing = await session.get(Conversation, item.conversation_id)
        if existing is not None and existing.project_id == project.id:
            return existing
    model = (project.agent_models or {}).get(item.assignee_ref or "", "") or settings.default_model
    conversation = Conversation(
        user_id=user.id,
        project_id=project.id,
        agent_key=item.assignee_ref,
        title=(item.title or "Задача проекта")[:80],
        model=model or "",
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation


async def _assert_no_output_conflict(
    session: AsyncSession, project: Project, item: ProjectWorkItem
) -> None:
    outputs = list(
        await session.scalars(
            select(ProjectWorkItemMaterial.file_id).where(
                ProjectWorkItemMaterial.item_id == item.id,
                ProjectWorkItemMaterial.role == "output",
            )
        )
    )
    if not outputs:
        return
    other = await session.scalar(
        select(ProjectWorkItemMaterial.item_id)
        .join(ProjectWorkItem, ProjectWorkItem.id == ProjectWorkItemMaterial.item_id)
        .where(
            ProjectWorkItemMaterial.file_id.in_(outputs),
            ProjectWorkItemMaterial.role == "output",
            ProjectWorkItem.project_id == project.id,
            ProjectWorkItem.id != item.id,
            ProjectWorkItem.status.in_(("in_progress", "review")),
        )
        .limit(1)
    )
    if other is not None:
        raise ValidationError(
            "another active work item already writes this material; "
            "wait for it to finish or pick another output"
        )


async def _active_queue_item(session: AsyncSession, item: ProjectWorkItem) -> AgentQueueItem | None:
    return await session.scalar(
        select(AgentQueueItem)
        .where(
            AgentQueueItem.work_item_id == item.id,
            AgentQueueItem.status.in_(("queued", "claimed", "running")),
        )
        .order_by(AgentQueueItem.created_at.desc())
        .limit(1)
    )


async def start_work_item_run(
    session: AsyncSession,
    user: User,
    project: Project,
    item: ProjectWorkItem,
    settings: Settings,
) -> AgentQueueItem:
    """Queue a run for a work item (A3). Idempotent while one is active."""
    if item.status not in ("ready", "in_progress"):
        raise ValidationError("work item must be ready to run")
    if item.hold not in ("none",):
        raise ValidationError("clear the hold before running")
    if item.assignee_kind != "agent" or not item.assignee_ref:
        raise ValidationError("a work item needs an agent assignee to run")
    if not agent_queue.enabled(settings):
        # Without the durable queue there is no executor to run the item.
        raise ValidationError("the durable queue is disabled; enable it to run work items")
    active = await _active_queue_item(session, item)
    if active is not None:
        return active
    dependencies = [uuid.UUID(str(dep)) for dep in (item.dependencies or [])]
    await _validate_dependencies(session, project, dependencies, item.id)
    if dependencies:
        accepted = set(
            await session.scalars(
                select(ProjectWorkItem.id).where(
                    ProjectWorkItem.project_id == project.id,
                    ProjectWorkItem.user_id == project.user_id,
                    ProjectWorkItem.id.in_(dependencies),
                    ProjectWorkItem.status == "accepted",
                )
            )
        )
        if accepted != set(dependencies):
            raise ValidationError("all dependencies must be accepted before running")
    await _assert_no_output_conflict(session, project, item)
    conversation = await _ensure_task_conversation(session, user, project, item, settings)
    attempt = int(
        await session.scalar(
            select(func.count(AgentQueueItem.id)).where(AgentQueueItem.work_item_id == item.id)
        )
        or 0
    )
    queue_item, _ = await agent_queue.enqueue_turn(
        session,
        user,
        conversation,
        content=_task_prompt(item),
        idempotency_key=f"wi-{item.id}-{attempt}",
        kind="work_item",
        work_item_id=item.id,
    )
    item.conversation_id = conversation.id
    item.status = "in_progress"
    item.hold = "none"
    await _add_event(session, item, user.id, "run_queued")
    await session.commit()
    await session.refresh(queue_item)
    return queue_item


async def cancel_work_item_run(
    session: AsyncSession, user: User, project: Project, item: ProjectWorkItem
) -> bool:
    active = await _active_queue_item(session, item)
    if active is None:
        return False
    active.status = "cancelled"
    active.finished_at = _now()
    item.hold = "cancelled"
    if item.run_id is not None:
        run = await session.get(AgentRun, item.run_id)
        if run is not None and run.cancel_requested_at is None:
            run.cancel_requested_at = _now()
    await _add_event(session, item, user.id, "run_cancelled")
    await session.commit()
    return True


async def execute_work_item_queue_item(
    database, settings: Settings, provider, queue_item_id: uuid.UUID
) -> None:
    """Run one work item's role chain (executor + independent reviewer).

    Called by the durable queue executor (`agent_queue.process_item`) so the work
    item reuses the single executor, journal and quota machinery.
    """
    from app.services import agent_journal
    from app.services.role_chain import run_role_chain

    async with database.session_factory() as session:
        queue_item = await session.get(AgentQueueItem, queue_item_id)
        if queue_item is None or queue_item.status not in ("claimed", "running"):
            return
        item = (
            await session.get(ProjectWorkItem, queue_item.work_item_id)
            if queue_item.work_item_id is not None
            else None
        )
        user = await session.get(User, queue_item.user_id)
        conversation = await session.get(Conversation, queue_item.conversation_id)
        if item is None or user is None or conversation is None:
            queue_item.status = "failed"
            queue_item.error = "work item or conversation missing"
            queue_item.finished_at = _now()
            await session.commit()
            return
        project = await session.get(Project, item.project_id)
        if project is None:
            queue_item.status = "failed"
            queue_item.error = "project missing"
            queue_item.finished_at = _now()
            await session.commit()
            return

        async with database.session_factory() as journal:
            run_id = await agent_journal.start_run(
                journal,
                conversation,
                user=user,
                kind="subagent",
                model=conversation.model,
            )
        queue_item.status = "running"
        queue_item.run_id = run_id
        queue_item.started_at = _now()
        item.status = "in_progress"
        item.run_id = run_id
        await _add_event(session, item, user.id, "run_started")
        await session.commit()

        from app.services.quotas import check_quota

        try:
            await check_quota(session, user.id, settings)
        except Exception as exc:  # noqa: BLE001 - quota/limit stops the run cleanly
            error = str(exc) or "лимит расхода исчерпан"
            async with database.session_factory() as journal:
                await agent_journal.finish_run(journal, run_id, status="failed")
            queue_item.status = "failed"
            queue_item.error = error
            queue_item.finished_at = _now()
            item.hold = "error"
            await _add_event(session, item, user.id, "run_failed", message=error)
            await session.commit()
            return

        roles = [item.assignee_ref] if item.assignee_ref else []
        if (
            item.reviewer_kind == "agent"
            and item.reviewer_ref
            and item.reviewer_ref != item.assignee_ref
        ):
            roles.append(item.reviewer_ref)

        final_text = ""
        error: str | None = None
        cancelled = False
        in_tokens = 0
        out_tokens = 0
        cost_rub = 0.0

        async def _should_stop() -> bool:
            # A concurrent cancel (different session) flips the queue item to
            # cancelled; stop at the next role boundary.
            await session.refresh(queue_item)
            return queue_item.status == "cancelled"

        try:
            async for event in run_role_chain(
                session,
                provider,
                settings,
                user,
                conversation,
                _task_prompt(item),
                roles=roles,
                persist=True,
                should_stop=_should_stop,
            ):
                if event.kind == "cancelled":
                    cancelled = True
                if event.kind == "error":
                    error = event.error or "ошибка цепочки ролей"
                if event.kind in ("done", "cancelled"):
                    in_tokens = event.input_tokens
                    out_tokens = event.output_tokens
                    cost_rub = event.cost_rub
                if event.kind == "done":
                    final_text = event.text or ""
        except Exception:  # noqa: BLE001 - record the failure, never crash the loop
            logger.exception("work item run failed item=%s", item.id)
            error = "исполнение не удалось"

        await session.refresh(queue_item)
        cancelled = cancelled or queue_item.status == "cancelled"
        run_status = "cancelled" if cancelled else ("failed" if error else "done")
        async with database.session_factory() as journal:
            # The role chain already charged the user per role; only record the
            # totals on the run row here (accrue=False).
            await agent_journal.finish_run(
                journal,
                run_id,
                status=run_status,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                cost_rub=cost_rub,
                accrue=False,
            )

        # Close the narrow window: a cancel that landed during finish_run must
        # still win; the queue item is the source of truth.
        await session.refresh(queue_item)
        if queue_item.status == "cancelled":
            cancelled = True
            async with database.session_factory() as journal:
                await agent_journal.finish_run(journal, run_id, status="cancelled")

        queue_item.finished_at = _now()
        if cancelled:
            # cancel_work_item_run already logged the `run_cancelled` event.
            queue_item.status = "cancelled"
            item.status = "ready"
            item.hold = "cancelled"
        elif error:
            queue_item.status = "failed"
            queue_item.error = error
            item.hold = "error"
            await _add_event(session, item, user.id, "run_failed", message=error)
        else:
            queue_item.status = "done"
            item.status = "review"
            item.hold = "none"
            item.result_summary = (final_text or "")[:8_000]
            await _add_event(
                session, item, user.id, "run_finished", message=(final_text or "")[:2_000]
            )
        await session.commit()
