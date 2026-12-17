from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

WorkItemStatus = Literal["proposed", "ready", "in_progress", "review", "accepted"]
WorkItemHold = Literal["none", "waiting_user", "blocked", "error", "cancelled"]
WorkItemPriority = Literal["low", "normal", "high", "urgent"]
AssigneeKind = Literal["agent", "human"]
MaterialRole = Literal["source", "input", "output"]


class WorkItemMaterialInput(BaseModel):
    file_id: uuid.UUID
    role: MaterialRole = "input"


class WorkItemCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=8_000)
    expected_result: str | None = Field(default=None, max_length=8_000)
    status: WorkItemStatus = "proposed"
    priority: WorkItemPriority = "normal"
    assignee_kind: AssigneeKind | None = None
    assignee_ref: str | None = Field(default=None, max_length=120)
    reviewer_kind: AssigneeKind | None = None
    reviewer_ref: str | None = Field(default=None, max_length=120)
    position: int | None = None
    dependencies: list[uuid.UUID] = Field(default_factory=list)
    materials: list[WorkItemMaterialInput] = Field(default_factory=list)


class WorkItemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=8_000)
    expected_result: str | None = Field(default=None, max_length=8_000)
    status: WorkItemStatus | None = None
    priority: WorkItemPriority | None = None
    hold: WorkItemHold | None = None
    assignee_kind: AssigneeKind | None = None
    assignee_ref: str | None = Field(default=None, max_length=120)
    reviewer_kind: AssigneeKind | None = None
    reviewer_ref: str | None = Field(default=None, max_length=120)
    position: int | None = None
    dependencies: list[uuid.UUID] | None = None
    materials: list[WorkItemMaterialInput] = Field(default_factory=list)
    result_summary: str | None = Field(default=None, max_length=8_000)


class WorkItemEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    message: str | None
    created_at: datetime


class WorkItemMaterialRead(BaseModel):
    file_id: uuid.UUID
    name: str
    path: str
    role: str
    material_kind: str


class WorkItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    goal: str | None
    expected_result: str | None
    status: str
    hold: str
    priority: WorkItemPriority = "normal"
    assignee_kind: str | None
    assignee_ref: str | None
    reviewer_kind: str | None
    reviewer_ref: str | None
    position: int
    dependencies: list[uuid.UUID]
    result_summary: str | None
    result_file_id: uuid.UUID | None
    run_id: uuid.UUID | None
    conversation_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
    materials: list[WorkItemMaterialRead] = Field(default_factory=list)


class WorkItemDetail(WorkItemRead):
    events: list[WorkItemEventRead] = Field(default_factory=list)


class RequestChanges(BaseModel):
    notes: str = Field(min_length=1, max_length=8_000)
    # Where the item should go back to (defaults to ready).
    to_status: Literal["ready", "in_progress"] = "ready"


class OverviewNow(BaseModel):
    id: uuid.UUID
    title: str
    status: str


class OverviewRead(BaseModel):
    goal: str | None
    description: str | None
    now: list[OverviewNow] = Field(default_factory=list)
    next: list[OverviewNow] = Field(default_factory=list)
    needs_decision: list[OverviewNow] = Field(default_factory=list)
    blocked: list[OverviewNow] = Field(default_factory=list)
    stage: int
    total: int
    last_decisions: list[str] = Field(default_factory=list)
    last_results: list[str] = Field(default_factory=list)


class TeamCardRead(BaseModel):
    kind: Literal["agent", "human"]
    ref: str
    name: str
    project_title: str | None = None
    reports_to: str | None = None
    project_skills: list[str] = Field(default_factory=list)
    responsibility: str | None
    model: str | None
    skills: list[str] = Field(default_factory=list)
    hands_off_to: str | None
    reviews: str | None
    active_items: int
    state: str


class TeamCardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_title: str | None = Field(default=None, max_length=200)
    responsibility: str | None = Field(default=None, max_length=8_000)
    reports_to: str | None = Field(default=None, max_length=120)
    project_skills: list[str] = Field(default_factory=list, max_length=100)
    hands_off_to: str | None = Field(default=None, max_length=120)
    reviews: str | None = Field(default=None, max_length=120)


class TeamRead(BaseModel):
    members: list[TeamCardRead] = Field(default_factory=list)
    # Human invitations are not implemented yet; the UI must not present them as ready.
    human_invites_available: bool = False


class MaterialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    path: str
    mime: str
    size_bytes: int
    material_kind: str
    updated_at: datetime


class MaterialsRead(BaseModel):
    source: list[MaterialRead] = Field(default_factory=list)
    working: list[MaterialRead] = Field(default_factory=list)
    result: list[MaterialRead] = Field(default_factory=list)
    archive: list[MaterialRead] = Field(default_factory=list)
    toc: list[str] = Field(default_factory=list)


class MaterialContextRead(BaseModel):
    file_id: uuid.UUID
    used_in: list[OverviewNow] = Field(default_factory=list)
    replaces: list[str] = Field(default_factory=list)
    versions: int = 0


class MaterialKindUpdate(BaseModel):
    material_kind: Literal["source", "working", "result", "archive"]


class SuggestionCreate(BaseModel):
    kind: Literal["idea", "task", "plan_change", "decision"] = "idea"
    content: str = Field(min_length=1, max_length=20_000)
    conversation_id: uuid.UUID | None = None


class SuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    content: str
    status: str
    created_at: datetime


class SuggestionAccept(BaseModel):
    # Optionally turn an accepted suggestion into a work item with this title.
    create_item: bool = False


class WorkspaceConfig(BaseModel):
    enabled: bool


class WorkItemRunRead(BaseModel):
    queue_item_id: uuid.UUID
    run_id: uuid.UUID | None
    status: str


class WorkItemCancelRead(BaseModel):
    cancelled: bool
