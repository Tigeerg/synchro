"""Personal assistant core: tasks, goals, events and notes (Step 4.5.1).

Every query is scoped by ``user_id``; another user's record is reported as 404.
Routes stay thin and delegate here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event
from app.models.goal import Goal
from app.models.note import Note
from app.models.task import Task
from app.models.task_list import TaskList
from app.models.user import User
from app.schemas.assistant import (
    AgendaToday,
    EventCreate,
    EventRead,
    EventUpdate,
    GoalCreate,
    GoalUpdate,
    NoteCreate,
    NoteUpdate,
    TaskCreate,
    TaskListCreate,
    TaskListUpdate,
    TaskRead,
    TaskUpdate,
)
from app.services.errors import NotFoundError


def _now() -> datetime:
    return datetime.now(UTC)


def _normalize_labels(labels: list[str] | None) -> list[str]:
    if not labels:
        return []
    result: list[str] = []
    for item in labels:
        text = str(item).strip().lstrip("#").lower()
        if text and text not in result:
            result.append(text[:40])
    return result[:20]


def start_of_day(now: datetime) -> datetime:
    return datetime.combine(now.date(), time.min, tzinfo=now.tzinfo or UTC)


def end_of_day(now: datetime) -> datetime:
    return datetime.combine(now.date(), time.max, tzinfo=now.tzinfo or UTC)


# --- tasks ------------------------------------------------------------------


async def _task_or_404(session: AsyncSession, user: User, task_id: uuid.UUID) -> Task:
    task = await session.scalar(select(Task).where(Task.id == task_id, Task.user_id == user.id))
    if task is None:
        raise NotFoundError("task not found")
    return task


async def _owned_reference(
    session: AsyncSession, model, user_id: uuid.UUID, value: uuid.UUID | None
) -> uuid.UUID | None:
    """Return ``value`` if the referenced row belongs to the user, else 404."""
    if value is None:
        return None
    row = await session.scalar(select(model).where(model.id == value, model.user_id == user_id))
    if row is None:
        raise NotFoundError("referenced record not found")
    return value


async def list_tasks(
    session: AsyncSession,
    user: User,
    *,
    status: str | None = None,
    category: str | None = None,
    due_from: datetime | None = None,
    due_to: datetime | None = None,
    q: str | None = None,
    list_id: uuid.UUID | None = None,
    label: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> tuple[list[Task], int]:
    conditions = [Task.user_id == user.id]
    if list_id is not None:
        conditions.append(Task.list_id == list_id)
    else:
        # Flat views show real items, not list headings.
        conditions.append(Task.kind == "item")
    # Labels are filtered in Python: JSON serialisation differs between SQLite and
    # PostgreSQL, so a LIKE on the raw JSON is unreliable for non-ASCII labels.
    if status:
        conditions.append(Task.status == status)
    if category:
        conditions.append(Task.category == category)
    if due_from is not None:
        conditions.append(Task.due_at >= due_from)
    if due_to is not None:
        conditions.append(Task.due_at <= due_to)
    if q:
        pattern = f"%{q.strip()}%"
        conditions.append(or_(Task.title.ilike(pattern), Task.description.ilike(pattern)))

    order = (
        (Task.position.asc(), Task.created_at.asc())
        if list_id is not None
        else (Task.due_at.is_(None), Task.due_at.asc(), Task.created_at.desc())
    )
    if label:
        wanted = label.strip().lower()
        all_rows = list(await session.scalars(select(Task).where(*conditions).order_by(*order)))
        filtered = [
            task
            for task in all_rows
            if isinstance(task.labels, list) and wanted in [str(x).lower() for x in task.labels]
        ]
        return filtered[offset : offset + limit], len(filtered)
    total = await session.scalar(select(func.count(Task.id)).where(*conditions)) or 0
    rows = await session.scalars(
        select(Task).where(*conditions).order_by(*order).limit(limit).offset(offset)
    )
    return list(rows), int(total)


async def create_task(session: AsyncSession, user: User, payload: TaskCreate) -> Task:
    goal_id = await _owned_reference(session, Goal, user.id, payload.goal_id)
    event_id = await _owned_reference(session, Event, user.id, payload.event_id)
    list_id = await _owned_reference(session, TaskList, user.id, payload.list_id)
    # A task may reference a project/conversation; both must belong to the user
    # (otherwise a guessed id would leak/attach to another account's rows).
    if payload.project_id is not None:
        from app.services.projects import get_owned_project

        await get_owned_project(session, user, payload.project_id)
    if payload.conversation_id is not None:
        from app.services.conversations import get_owned_conversation

        await get_owned_conversation(session, user, payload.conversation_id)
    position = payload.position
    if list_id is not None and position is None:
        max_pos = await session.scalar(
            select(func.max(Task.position)).where(Task.list_id == list_id)
        )
        position = (max_pos or 0) + 1
    task = Task(
        user_id=user.id,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        due_at=payload.due_at,
        due_window=payload.due_window,
        due_note=payload.due_note,
        category=payload.category,
        recurrence=payload.recurrence,
        goal_id=goal_id,
        event_id=event_id,
        project_id=payload.project_id,
        conversation_id=payload.conversation_id,
        kind=payload.kind,
        list_id=list_id,
        position=position or 0,
        labels=_normalize_labels(payload.labels),
        parent_id=payload.parent_id,
        reminder_at=payload.reminder_at,
        status="open",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def update_task(
    session: AsyncSession, user: User, task_id: uuid.UUID, payload: TaskUpdate
) -> Task:
    task = await _task_or_404(session, user, task_id)
    data = payload.model_dump(exclude_unset=True)
    if "goal_id" in data:
        data["goal_id"] = await _owned_reference(session, Goal, user.id, data["goal_id"])
    if "event_id" in data:
        data["event_id"] = await _owned_reference(session, Event, user.id, data["event_id"])
    if "list_id" in data:
        data["list_id"] = await _owned_reference(session, TaskList, user.id, data["list_id"])
    if "labels" in data:
        data["labels"] = _normalize_labels(data["labels"])
    if "parent_id" in data and data["parent_id"] is not None:
        parent = await _task_or_404(session, user, data["parent_id"])
        if parent.id == task.id:
            raise NotFoundError("a task cannot be its own parent")
        if parent.parent_id is not None:
            raise NotFoundError("subtasks support one level only")
        data["parent_id"] = parent.id
    for field, value in data.items():
        setattr(task, field, value)
    if "status" in data:
        task.completed_at = _now() if data["status"] == "done" else None
    await session.commit()
    await session.refresh(task)
    return task


async def complete_task(session: AsyncSession, user: User, task_id: uuid.UUID) -> Task:
    task = await _task_or_404(session, user, task_id)
    task.status = "done"
    task.completed_at = _now()
    await session.commit()
    await session.refresh(task)
    return task


async def delete_task(session: AsyncSession, user: User, task_id: uuid.UUID) -> None:
    task = await _task_or_404(session, user, task_id)
    await session.delete(task)
    await session.commit()


async def add_subtask(session: AsyncSession, user: User, parent_id: uuid.UUID, title: str) -> Task:
    """Create a one-level subtask under an owned parent task."""
    parent = await _task_or_404(session, user, parent_id)
    if parent.parent_id is not None:
        raise NotFoundError("subtasks support one level only")
    task = Task(
        user_id=user.id,
        title=title.strip()[:200],
        kind="item",
        parent_id=parent.id,
        list_id=parent.list_id,
        status="open",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def quick_add_task(session: AsyncSession, user: User, text: str) -> Task:
    """Deterministic quick-add: labels (#), priority (!), list (@), simple dates."""
    from app.services.quick_add import parse_quick_add

    parsed = parse_quick_add(text)
    list_id = None
    if parsed.list_name:
        list_row = await session.scalar(
            select(TaskList).where(
                TaskList.user_id == user.id,
                func.lower(TaskList.title) == parsed.list_name.lower(),
            )
        )
        list_id = list_row.id if list_row is not None else None
    payload = TaskCreate(
        title=parsed.title or text.strip()[:200],
        labels=parsed.labels,
        priority=parsed.priority,
        due_at=parsed.due_at,
        list_id=list_id,
    )
    return await create_task(session, user, payload)


# --- task lists -------------------------------------------------------------


async def _task_list_or_404(session: AsyncSession, user: User, list_id: uuid.UUID) -> TaskList:
    row = await session.scalar(
        select(TaskList).where(TaskList.id == list_id, TaskList.user_id == user.id)
    )
    if row is None:
        raise NotFoundError("task list not found")
    return row


async def list_task_lists(session: AsyncSession, user: User) -> list[TaskList]:
    rows = await session.scalars(
        select(TaskList)
        .where(TaskList.user_id == user.id)
        .order_by(TaskList.position.asc(), TaskList.created_at.asc())
    )
    return list(rows)


async def get_task_list(session: AsyncSession, user: User, list_id: uuid.UUID) -> TaskList:
    return await _task_list_or_404(session, user, list_id)


async def create_task_list(session: AsyncSession, user: User, payload: TaskListCreate) -> TaskList:
    position = payload.position
    if position is None:
        max_pos = await session.scalar(
            select(func.max(TaskList.position)).where(TaskList.user_id == user.id)
        )
        position = (max_pos or 0) + 1
    row = TaskList(
        user_id=user.id,
        title=payload.title,
        description=payload.description,
        position=position,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def update_task_list(
    session: AsyncSession, user: User, list_id: uuid.UUID, payload: TaskListUpdate
) -> TaskList:
    row = await _task_list_or_404(session, user, list_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await session.commit()
    await session.refresh(row)
    return row


async def delete_task_list(session: AsyncSession, user: User, list_id: uuid.UUID) -> None:
    row = await _task_list_or_404(session, user, list_id)
    # Remove entries explicitly so this works without DB-level FK cascade too.
    await session.execute(delete(Task).where(Task.list_id == list_id, Task.user_id == user.id))
    await session.delete(row)
    await session.commit()


# --- goals ------------------------------------------------------------------


async def _goal_or_404(session: AsyncSession, user: User, goal_id: uuid.UUID) -> Goal:
    goal = await session.scalar(select(Goal).where(Goal.id == goal_id, Goal.user_id == user.id))
    if goal is None:
        raise NotFoundError("goal not found")
    return goal


async def list_goals(
    session: AsyncSession, user: User, *, status: str | None = None, horizon: str | None = None
) -> list[Goal]:
    conditions = [Goal.user_id == user.id]
    if status:
        conditions.append(Goal.status == status)
    if horizon:
        conditions.append(Goal.horizon == horizon)
    rows = await session.scalars(select(Goal).where(*conditions).order_by(Goal.created_at.desc()))
    return list(rows)


async def create_goal(session: AsyncSession, user: User, payload: GoalCreate) -> Goal:
    goal = Goal(
        user_id=user.id,
        title=payload.title,
        description=payload.description,
        horizon=payload.horizon,
        status=payload.status,
        project_id=payload.project_id,
    )
    session.add(goal)
    await session.commit()
    await session.refresh(goal)
    return goal


async def update_goal(
    session: AsyncSession, user: User, goal_id: uuid.UUID, payload: GoalUpdate
) -> Goal:
    goal = await _goal_or_404(session, user, goal_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(goal, field, value)
    await session.commit()
    await session.refresh(goal)
    return goal


async def delete_goal(session: AsyncSession, user: User, goal_id: uuid.UUID) -> None:
    goal = await _goal_or_404(session, user, goal_id)
    await session.delete(goal)
    await session.commit()


# --- events -----------------------------------------------------------------


async def _event_or_404(session: AsyncSession, user: User, event_id: uuid.UUID) -> Event:
    event = await session.scalar(
        select(Event).where(Event.id == event_id, Event.user_id == user.id)
    )
    if event is None:
        raise NotFoundError("event not found")
    return event


async def list_events(
    session: AsyncSession,
    user: User,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[Event]:
    conditions = [Event.user_id == user.id]
    if date_from is not None:
        conditions.append(Event.starts_at >= date_from)
    if date_to is not None:
        conditions.append(Event.starts_at <= date_to)
    rows = await session.scalars(select(Event).where(*conditions).order_by(Event.starts_at.asc()))
    return list(rows)


async def create_event(session: AsyncSession, user: User, payload: EventCreate) -> Event:
    event = Event(
        user_id=user.id,
        title=payload.title,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        all_day=payload.all_day,
        location=payload.location,
        note=payload.note,
        reminder_minutes=payload.reminder_minutes,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    return event


async def update_event(
    session: AsyncSession, user: User, event_id: uuid.UUID, payload: EventUpdate
) -> Event:
    event = await _event_or_404(session, user, event_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(event, field, value)
    await session.commit()
    await session.refresh(event)
    return event


async def delete_event(session: AsyncSession, user: User, event_id: uuid.UUID) -> None:
    event = await _event_or_404(session, user, event_id)
    await session.delete(event)
    await session.commit()


# --- notes ------------------------------------------------------------------


async def _note_or_404(session: AsyncSession, user: User, note_id: uuid.UUID) -> Note:
    note = await session.scalar(select(Note).where(Note.id == note_id, Note.user_id == user.id))
    if note is None:
        raise NotFoundError("note not found")
    return note


async def list_notes(
    session: AsyncSession,
    user: User,
    *,
    q: str | None = None,
    tag: str | None = None,
    archived: bool = False,
    trashed: bool = False,
) -> list[Note]:
    conditions = [Note.user_id == user.id]
    conditions.append(Note.deleted_at.is_not(None) if trashed else Note.deleted_at.is_(None))
    if not trashed:
        conditions.append(Note.archived.is_(archived))
    if q:
        pattern = f"%{q.strip()}%"
        conditions.append(or_(Note.title.ilike(pattern), Note.body.ilike(pattern)))
    rows = await session.scalars(
        select(Note).where(*conditions).order_by(Note.pinned.desc(), Note.updated_at.desc())
    )
    notes = list(rows)
    if tag:
        notes = [note for note in notes if isinstance(note.tags, list) and tag in note.tags]
    return notes


async def create_note(session: AsyncSession, user: User, payload: NoteCreate) -> Note:
    note = Note(
        user_id=user.id,
        title=payload.title,
        body=payload.body,
        tags=list(payload.tags or []),
        kind=payload.kind,
        color=payload.color,
        checklist=payload.checklist,
        reminder_at=payload.reminder_at,
    )
    session.add(note)
    await session.commit()
    await session.refresh(note)
    return note


async def update_note(
    session: AsyncSession, user: User, note_id: uuid.UUID, payload: NoteUpdate
) -> Note:
    note = await _note_or_404(session, user, note_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(note, field, value)
    await session.commit()
    await session.refresh(note)
    return note


async def delete_note(
    session: AsyncSession, user: User, note_id: uuid.UUID, *, hard: bool = False
) -> None:
    """Soft-delete (Keep-style trash) by default; ``hard`` removes it forever."""
    note = await _note_or_404(session, user, note_id)
    if hard:
        await session.delete(note)
    else:
        note.deleted_at = _now()
    await session.commit()


async def restore_note(session: AsyncSession, user: User, note_id: uuid.UUID) -> Note:
    note = await _note_or_404(session, user, note_id)
    note.deleted_at = None
    note.archived = False
    await session.commit()
    await session.refresh(note)
    return note


# --- single-record reads ----------------------------------------------------


async def get_task(session: AsyncSession, user: User, task_id: uuid.UUID) -> Task:
    return await _task_or_404(session, user, task_id)


async def get_goal(session: AsyncSession, user: User, goal_id: uuid.UUID) -> Goal:
    return await _goal_or_404(session, user, goal_id)


async def get_event(session: AsyncSession, user: User, event_id: uuid.UUID) -> Event:
    return await _event_or_404(session, user, event_id)


async def get_note(session: AsyncSession, user: User, note_id: uuid.UUID) -> Note:
    return await _note_or_404(session, user, note_id)


# --- agenda -----------------------------------------------------------------


async def agenda_today(
    session: AsyncSession, user: User, *, now: datetime | None = None
) -> AgendaToday:
    """Today's digest: tasks due today, overdue tasks and the day's events."""
    now = now or _now()
    day_start = start_of_day(now)
    day_end = end_of_day(now)

    today_rows = await session.scalars(
        select(Task)
        .where(
            Task.user_id == user.id,
            Task.kind == "item",
            Task.status != "done",
            Task.due_at >= day_start,
            Task.due_at <= day_end,
        )
        .order_by(Task.due_at.asc())
    )
    overdue_rows = await session.scalars(
        select(Task)
        .where(
            Task.user_id == user.id,
            Task.kind == "item",
            Task.status != "done",
            Task.due_at < day_start,
        )
        .order_by(Task.due_at.asc())
    )
    events = await list_events(session, user, date_from=day_start, date_to=day_end)
    return AgendaToday(
        date=now.date().isoformat(),
        tasks_today=[TaskRead.model_validate(row) for row in today_rows],
        tasks_overdue=[TaskRead.model_validate(row) for row in overdue_rows],
        events_today=[EventRead.model_validate(row) for row in events],
    )
