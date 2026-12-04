"""Project workspace: work items, overview, materials, team, suggestions (A2).

Single home for the business logic behind docs/06-contracts/project-workspace-design.md.
Reuses catalog roles, project files/versions, agent runs and confirmations instead
of rebuilding them.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.loader import get_agent
from app.core.config import Settings
from app.models.chat import Conversation
from app.models.file_version import WorkspaceFileVersion
from app.models.project import Project
from app.models.project_work_item import (
    ASSIGNEE_KINDS,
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
    TeamRead,
    WorkItemCreate,
    WorkItemDetail,
    WorkItemEventRead,
    WorkItemMaterialRead,
    WorkItemRead,
    WorkItemUpdate,
)
from app.services.errors import NotFoundError, ValidationError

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
            .where(ProjectWorkItemMaterial.item_id == item_id)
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
    position = payload.position
    if position is None:
        position = (
            await session.scalar(
                select(func.coalesce(func.max(ProjectWorkItem.position), -1)).where(
                    ProjectWorkItem.project_id == project.id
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


async def update_work_item(
    session: AsyncSession,
    user: User,
    project: Project,
    item_id: uuid.UUID,
    payload: WorkItemUpdate,
) -> WorkItemRead:
    item = await get_owned_item(session, project, item_id)
    _validate_choice(payload.status, WORK_ITEM_STATUSES, "status")
    _validate_choice(payload.hold, WORK_ITEM_HOLDS, "hold")
    _validate_assignee(payload.assignee_kind, payload.assignee_ref, "assignee")
    _validate_assignee(payload.reviewer_kind, payload.reviewer_ref, "reviewer")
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
    if payload.title is not None:
        item.title = payload.title
    if payload.goal is not None:
        item.goal = payload.goal
    if payload.expected_result is not None:
        item.expected_result = payload.expected_result
    if payload.hold is not None:
        item.hold = payload.hold
    if payload.assignee_kind is not None or payload.assignee_ref is not None:
        item.assignee_kind = payload.assignee_kind
        item.assignee_ref = payload.assignee_ref
    if payload.reviewer_kind is not None or payload.reviewer_ref is not None:
        item.reviewer_kind = payload.reviewer_kind
        item.reviewer_ref = payload.reviewer_ref
    if payload.position is not None:
        item.position = payload.position
    if payload.dependencies is not None:
        item.dependencies = [str(dep) for dep in payload.dependencies]
    if payload.result_summary is not None:
        item.result_summary = payload.result_summary
    await session.commit()
    await session.refresh(item)
    return await _to_read(session, item)


async def delete_work_item(session: AsyncSession, project: Project, item_id: uuid.UUID) -> None:
    item = await get_owned_item(session, project, item_id)
    if item.status not in ("proposed", "accepted") and item.hold != "cancelled":
        raise ValidationError("only proposed/accepted/cancelled items can be deleted")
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
            .where(ProjectWorkItem.project_id == project.id)
            .order_by(ProjectWorkItem.position.asc(), ProjectWorkItem.created_at.asc())
        )
    )
    by_id = {item.id: item for item in items}
    accepted_ids = {item.id for item in items if item.status == "accepted"}

    def deps_done(item: ProjectWorkItem) -> bool:
        return all(
            (uuid.UUID(str(dep)) in accepted_ids) for dep in (item.dependencies or []) if str(dep)
        )

    now = [_overview_now(i) for i in items if i.status in _ACTIVE_STATUSES]
    next_items = [
        _overview_now(i) for i in items if i.status == "ready" and i.hold == "none" and deps_done(i)
    ]
    needs = [
        _overview_now(i)
        for i in items
        if i.hold == "waiting_user" or (i.status == "proposed" and i.hold == "none")
    ]
    blocked = [_overview_now(i) for i in items if i.hold == "blocked"]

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
    cards: list[TeamCardRead] = []
    items = list(
        await session.scalars(
            select(ProjectWorkItem).where(ProjectWorkItem.project_id == project.id)
        )
    )
    keys = list(project.agent_keys or [])
    for index, key in enumerate(keys):
        profile = get_agent(key)
        if profile is None:
            continue
        active = sum(
            1
            for i in items
            if i.assignee_ref == key
            and (i.status in _ACTIVE_STATUSES or i.hold in ("waiting_user", "blocked"))
        )
        reviews = next(
            (i.title for i in items if i.reviewer_ref == key and i.status == "review"),
            None,
        )
        cards.append(
            TeamCardRead(
                kind="agent",
                ref=key,
                name=profile.name,
                responsibility=profile.description,
                model=(project.agent_models or {}).get(key),
                skills=list(profile.skills),
                hands_off_to=(keys[index + 1] if index + 1 < len(keys) else None),
                reviews=reviews,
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


async def materials(session: AsyncSession, project: Project) -> MaterialsRead:
    rows = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project.id,
                WorkspaceFile.user_id == project.user_id,
                WorkspaceFile.name != ".keep",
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
            ProjectSuggestion.user_id == user.id,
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
            ProjectSuggestion.user_id == user.id,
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
