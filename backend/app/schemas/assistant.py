from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

TaskPriority = Literal["low", "medium", "high"]
TaskStatus = Literal["open", "in_progress", "needs_info", "done"]
TaskDueWindow = Literal["week", "month", "quarter"]
TaskKind = Literal["item", "heading"]
GoalHorizon = Literal["week", "month", "quarter", "year"]
GoalStatus = Literal["active", "done", "paused"]


class TaskListCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    position: int | None = None


class TaskListUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    position: int | None = None


class TaskListRead(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    position: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TaskListCollection(BaseModel):
    items: list[TaskListRead] = Field(default_factory=list)


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: TaskPriority = "medium"
    due_at: datetime | None = None
    due_window: TaskDueWindow | None = None
    due_note: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=64)
    recurrence: dict | None = None
    goal_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    kind: TaskKind = "item"
    list_id: uuid.UUID | None = None
    position: int | None = None
    labels: list[str] = Field(default_factory=list)
    parent_id: uuid.UUID | None = None
    reminder_at: datetime | None = None


class QuickAddRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    list_id: uuid.UUID | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    priority: TaskPriority | None = None
    due_at: datetime | None = None
    due_window: TaskDueWindow | None = None
    due_note: str | None = Field(default=None, max_length=120)
    status: TaskStatus | None = None
    category: str | None = Field(default=None, max_length=64)
    recurrence: dict | None = None
    goal_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    kind: TaskKind | None = None
    list_id: uuid.UUID | None = None
    position: int | None = None
    labels: list[str] | None = None
    parent_id: uuid.UUID | None = None
    reminder_at: datetime | None = None


class TaskRead(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    priority: str
    due_at: datetime | None
    due_window: str | None
    due_note: str | None
    status: str
    category: str | None
    recurrence: dict | None
    goal_id: uuid.UUID | None
    event_id: uuid.UUID | None
    project_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    kind: str
    list_id: uuid.UUID | None
    position: int
    labels: list[str] = Field(default_factory=list)
    parent_id: uuid.UUID | None = None
    reminder_at: datetime | None = None
    created_at: datetime

    @field_validator("labels", mode="before")
    @classmethod
    def _labels_or_empty(cls, value: object) -> object:
        return value or []

    updated_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class TaskList(BaseModel):
    items: list[TaskRead] = Field(default_factory=list)
    total: int = 0


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    horizon: GoalHorizon = "month"
    status: GoalStatus = "active"
    project_id: uuid.UUID | None = None


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    horizon: GoalHorizon | None = None
    status: GoalStatus | None = None
    project_id: uuid.UUID | None = None


class GoalRead(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    horizon: str
    status: str
    project_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GoalList(BaseModel):
    items: list[GoalRead] = Field(default_factory=list)


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    starts_at: datetime
    ends_at: datetime | None = None
    all_day: bool = False
    location: str | None = Field(default=None, max_length=300)
    note: str | None = None
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    all_day: bool | None = None
    location: str | None = Field(default=None, max_length=300)
    note: str | None = None
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)


class EventRead(BaseModel):
    id: uuid.UUID
    title: str
    starts_at: datetime
    ends_at: datetime | None
    all_day: bool
    location: str | None
    note: str | None
    reminder_minutes: int | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class EventList(BaseModel):
    items: list[EventRead] = Field(default_factory=list)


NoteKind = Literal["text", "checklist"]


class NoteCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str = ""
    tags: list[str] = Field(default_factory=list)
    kind: NoteKind = "text"
    color: str | None = Field(default=None, max_length=16)
    checklist: list[dict] | None = None
    reminder_at: datetime | None = None


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = None
    tags: list[str] | None = None
    kind: NoteKind | None = None
    color: str | None = Field(default=None, max_length=16)
    pinned: bool | None = None
    archived: bool | None = None
    checklist: list[dict] | None = None
    reminder_at: datetime | None = None


class NoteRead(BaseModel):
    id: uuid.UUID
    title: str | None
    body: str
    tags: list[str]
    kind: str
    color: str | None
    pinned: bool
    archived: bool
    checklist: list[dict] | None = None
    reminder_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class NoteList(BaseModel):
    items: list[NoteRead] = Field(default_factory=list)


class AgendaToday(BaseModel):
    """Today's digest: tasks due today, overdue tasks and the day's events."""

    date: str
    tasks_today: list[TaskRead] = Field(default_factory=list)
    tasks_overdue: list[TaskRead] = Field(default_factory=list)
    events_today: list[EventRead] = Field(default_factory=list)
