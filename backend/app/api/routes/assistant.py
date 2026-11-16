from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_session
from app.models.user import User
from app.schemas.assistant import (
    AgendaToday,
    EventCreate,
    EventList,
    EventRead,
    EventUpdate,
    GoalCreate,
    GoalList,
    GoalRead,
    GoalUpdate,
    NoteCreate,
    NoteList,
    NoteRead,
    NoteUpdate,
    TaskCreate,
    TaskList,
    TaskListCollection,
    TaskListCreate,
    TaskListRead,
    TaskListUpdate,
    TaskRead,
    TaskUpdate,
)
from app.services import assistant as service

router = APIRouter(tags=["assistant"])


# --- tasks ------------------------------------------------------------------


@router.get("/tasks", response_model=TaskList)
async def get_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    due_from: datetime | None = Query(default=None),
    due_to: datetime | None = Query(default=None),
    q: str | None = Query(default=None),
    list_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskList:
    items, total = await service.list_tasks(
        session,
        user,
        status=status_filter,
        category=category,
        due_from=due_from,
        due_to=due_to,
        q=q,
        list_id=list_id,
        limit=limit,
        offset=offset,
    )
    return TaskList(items=[TaskRead.model_validate(item) for item in items], total=total)


@router.post("/tasks", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def post_task(
    payload: TaskCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    return TaskRead.model_validate(await service.create_task(session, user, payload))


@router.get("/tasks/{task_id}", response_model=TaskRead)
async def get_task(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    return TaskRead.model_validate(await service.get_task(session, user, task_id))


@router.patch("/tasks/{task_id}", response_model=TaskRead)
async def patch_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    return TaskRead.model_validate(await service.update_task(session, user, task_id, payload))


@router.post("/tasks/{task_id}/complete", response_model=TaskRead)
async def post_task_complete(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    return TaskRead.model_validate(await service.complete_task(session, user, task_id))


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_task(session, user, task_id)


# --- task lists -------------------------------------------------------------


@router.get("/task-lists", response_model=TaskListCollection)
async def get_task_lists(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskListCollection:
    items = await service.list_task_lists(session, user)
    return TaskListCollection(items=[TaskListRead.model_validate(item) for item in items])


@router.post("/task-lists", response_model=TaskListRead, status_code=status.HTTP_201_CREATED)
async def post_task_list(
    payload: TaskListCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskListRead:
    return TaskListRead.model_validate(await service.create_task_list(session, user, payload))


@router.get("/task-lists/{list_id}", response_model=TaskListRead)
async def get_task_list(
    list_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskListRead:
    return TaskListRead.model_validate(await service.get_task_list(session, user, list_id))


@router.patch("/task-lists/{list_id}", response_model=TaskListRead)
async def patch_task_list(
    list_id: uuid.UUID,
    payload: TaskListUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskListRead:
    return TaskListRead.model_validate(
        await service.update_task_list(session, user, list_id, payload)
    )


@router.delete("/task-lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_list(
    list_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_task_list(session, user, list_id)


# --- goals ------------------------------------------------------------------


@router.get("/goals", response_model=GoalList)
async def get_goals(
    status_filter: str | None = Query(default=None, alias="status"),
    horizon: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> GoalList:
    items = await service.list_goals(session, user, status=status_filter, horizon=horizon)
    return GoalList(items=[GoalRead.model_validate(item) for item in items])


@router.post("/goals", response_model=GoalRead, status_code=status.HTTP_201_CREATED)
async def post_goal(
    payload: GoalCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> GoalRead:
    return GoalRead.model_validate(await service.create_goal(session, user, payload))


@router.patch("/goals/{goal_id}", response_model=GoalRead)
async def patch_goal(
    goal_id: uuid.UUID,
    payload: GoalUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> GoalRead:
    return GoalRead.model_validate(await service.update_goal(session, user, goal_id, payload))


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_goal(
    goal_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_goal(session, user, goal_id)


# --- events -----------------------------------------------------------------


@router.get("/events", response_model=EventList)
async def get_events(
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> EventList:
    items = await service.list_events(session, user, date_from=date_from, date_to=date_to)
    return EventList(items=[EventRead.model_validate(item) for item in items])


@router.post("/events", response_model=EventRead, status_code=status.HTTP_201_CREATED)
async def post_event(
    payload: EventCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> EventRead:
    return EventRead.model_validate(await service.create_event(session, user, payload))


@router.patch("/events/{event_id}", response_model=EventRead)
async def patch_event(
    event_id: uuid.UUID,
    payload: EventUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> EventRead:
    return EventRead.model_validate(await service.update_event(session, user, event_id, payload))


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_event(session, user, event_id)


# --- notes ------------------------------------------------------------------


@router.get("/notes", response_model=NoteList)
async def get_notes(
    q: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NoteList:
    items = await service.list_notes(session, user, q=q, tag=tag)
    return NoteList(items=[NoteRead.model_validate(item) for item in items])


@router.post("/notes", response_model=NoteRead, status_code=status.HTTP_201_CREATED)
async def post_note(
    payload: NoteCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NoteRead:
    return NoteRead.model_validate(await service.create_note(session, user, payload))


@router.patch("/notes/{note_id}", response_model=NoteRead)
async def patch_note(
    note_id: uuid.UUID,
    payload: NoteUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> NoteRead:
    return NoteRead.model_validate(await service.update_note(session, user, note_id, payload))


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(
    note_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_note(session, user, note_id)


# --- agenda -----------------------------------------------------------------


@router.get("/agenda/today", response_model=AgendaToday)
async def get_agenda_today(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AgendaToday:
    return await service.agenda_today(session, user)
