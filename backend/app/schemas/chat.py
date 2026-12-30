from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TagRead(ORMModel):
    id: uuid.UUID
    name: str
    color: str


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(default="#64748b", pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("tag name is empty")
        return stripped


class TagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("tag name is empty")
        return stripped


class TagList(BaseModel):
    items: list[TagRead]


class ConversationRead(BaseModel):
    id: uuid.UUID
    title: str
    mode: str = "standard"
    model: str
    system_prompt: str | None
    summary: str | None
    pinned: bool
    archived: bool
    tags: list[TagRead]
    message_count: int
    created_at: datetime
    updated_at: datetime
    project_id: uuid.UUID | None = None
    agent_key: str | None = None
    # Stored preset of a standalone thematic chat. Project chats keep this
    # NULL because their preset is derived from the project.
    preset_key: str | None = None
    project_name: str | None = None
    provider_profile_id: uuid.UUID | None = None
    style: Literal["brief", "normal", "detailed"] | None = None
    # Free-form behaviour/presentation prompt for Flow chats.
    style_prompt: str | None = None
    # Model used for image generation in this chat (NULL = platform default).
    image_model: str | None = None
    # "Исследователь" research mode (Step 2.2.3).
    research_mode: bool = False
    # Plan/Act (stage 9): plan first, read-only until the plan is approved.
    plan_mode: bool = False
    # Second-pass answer critic (stage 10b).
    critic_mode: bool = False
    # Focus Chain: persistent plan of the chat [{text, status}].
    plan: list[dict] | None = None
    # Hidden system chats (e.g. the embedded assistant chat) live outside the hub list.
    hidden: bool = False


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=120)
    system_prompt: str | None = Field(default=None, max_length=20_000)
    # A project is a folder of chats; preset/role live on the chat itself, so
    # preset_key/agent_key are valid with or without project_id.
    project_id: uuid.UUID | None = None
    agent_key: str | None = Field(default=None, max_length=64)
    preset_key: str | None = Field(default=None, max_length=64)
    # Chat-level API snapshot; without it the chat inherits the project's
    # provider, else the user default / global provider.
    provider_profile_id: uuid.UUID | None = None
    # Hidden system chats (e.g. the embedded assistant chat) stay out of the
    # hub conversation list but remain reachable by id.
    hidden: bool = False


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    system_prompt: str | None = Field(default=None, max_length=20_000)
    project_id: uuid.UUID | None = None
    pinned: bool | None = None
    archived: bool | None = None
    agent_key: str | None = Field(default=None, max_length=64)
    # Only valid outside a project: pick or clear the chat's API provider.
    provider_profile_id: uuid.UUID | None = None
    # Switch a standalone thematic chat to another preset (built-in key or
    # user:<uuid>). Project chats derive their preset from the project and
    # reject this field. A null value clears the preset back to a plain chat.
    preset_key: str | None = Field(default=None, max_length=64)
    # Answer style, used for Flow chats. NULL / "normal" change nothing.
    style: Literal["brief", "normal", "detailed"] | None = None
    # Free-form behaviour/presentation prompt for Flow chats (tone, manner).
    style_prompt: str | None = Field(default=None, max_length=2000)
    # Per-chat image-generation model (must be in settings.image_models).
    image_model: str | None = Field(default=None, max_length=120)
    # "Исследователь" research mode (Step 2.2.3).
    research_mode: bool | None = None
    # Plan/Act (stage 9): plan first, read-only until the plan is approved.
    plan_mode: bool | None = None
    # Second-pass answer critic (stage 10b): check and revise the answer.
    critic_mode: bool | None = None
    # Hide/show a system chat in the hub list (e.g. the embedded assistant chat).
    hidden: bool | None = None
    # Files policy when the chat moves into a project (Step B1-UI). Ignored
    # without a project change; the server still validates the target paths.
    chat_files: Literal["root", "chat_folder", "sort"] | None = None
    chat_file_map: dict[str, str] | None = Field(default=None, max_length=1000)

    @field_validator("chat_file_map")
    @classmethod
    def check_chat_file_map(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        for key, folder in value.items():
            if not key or len(key) > 300 or len(folder) > 300:
                raise ValueError("chat_file_map keys and folders must be 1..300 characters")
        return value

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("title is empty")
        return stripped


class TurnRequest(BaseModel):
    """A message accepted for durable execution (Stage 2.1)."""

    content: str = Field(min_length=1, max_length=100_000)
    model: str | None = Field(default=None, max_length=120)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list)

    @field_validator("content")
    @classmethod
    def strip_turn_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("content is empty")
        return stripped


class TurnAccepted(BaseModel):
    """What the client gets back immediately; execution happens elsewhere."""

    queue_item_id: uuid.UUID
    run_id: uuid.UUID | None = None
    status: str
    queue_position: int


class QueueItemRead(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    status: str
    mode: str
    content_preview: str
    run_id: uuid.UUID | None = None
    attempts: int
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AgentEventRead(BaseModel):
    seq: int
    type: str
    payload: dict
    created_at: datetime


class AgentRunRead(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    branch_id: uuid.UUID | None = None
    kind: str
    status: str
    model: str
    last_seq: int
    input_tokens: int
    output_tokens: int
    cost_rub: float
    partial_text: str | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class MovePreview(BaseModel):
    """What a project attach would do with this chat's files (B1-UI)."""

    # Relative paths the server would move: only files in the hidden "Вложения"
    # project. Empty for a chat that already belongs to a project.
    chat_files: list[str]
    # Whether the target project already has files or folders.
    project_has_files: bool
    # Every folder path in the target project (all ancestors).
    project_folders: list[str]


class SummaryUpdate(BaseModel):
    summary: str | None = Field(default=None, max_length=20_000)


class ConversationList(BaseModel):
    items: list[ConversationRead]
    total: int


class MessageStepRead(BaseModel):
    """One persisted tool step (an OpenCode-style message part)."""

    id: uuid.UUID
    skill: str
    status: Literal["running", "ok", "error", "pending"]
    summary: str | None = None
    detail: str | None = None


class MessagePartRead(BaseModel):
    """One ordered assistant message part (text, reasoning block or tool step)."""

    type: Literal["text", "tool", "reasoning"]
    text: str | None = None
    tool_run_id: uuid.UUID | None = None
    skill: str | None = None
    status: Literal["running", "ok", "error", "pending"] | None = None
    summary: str | None = None
    detail: str | None = None
    action: str | None = None


class MessageRead(ORMModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    sequence: int
    role: Literal["user", "assistant"]
    content: str
    model: str | None
    input_tokens: int
    output_tokens: int
    cost_rub: float
    created_at: datetime
    steps: list[MessageStepRead] = Field(default_factory=list)
    parts: list[MessagePartRead] = Field(default_factory=list)

    @field_validator("parts", mode="before")
    @classmethod
    def _parts_or_empty(cls, value: object) -> object:
        return value or []


class MessageList(BaseModel):
    items: list[MessageRead]
    has_more: bool


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    model: str | None = Field(default=None, max_length=120)

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message is empty")
        return stripped


class ChainRequest(BaseModel):
    """Run a task through a chain of roles (Куратор → Исполнитель → Ревьюер)."""

    task: str = Field(min_length=1, max_length=20_000)
    roles: list[str] | None = Field(default=None, max_length=5)

    @field_validator("task")
    @classmethod
    def strip_task(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("task is empty")
        return stripped


class SubagentRequest(BaseModel):
    """Run one role as a subagent whose result lands in a branch."""

    task: str = Field(min_length=1, max_length=20_000)
    role: str = Field(default="curator", max_length=64)
    parent_message_id: uuid.UUID | None = None

    @field_validator("task")
    @classmethod
    def strip_task(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("task is empty")
        return stripped


class ClassifyMessageRequest(BaseModel):
    """A mid-turn message to classify as a continuation or a new branch."""

    message: str = Field(min_length=1, max_length=20_000)
    current_task: str | None = Field(default=None, max_length=2_000)


class ClassifyMessageRead(BaseModel):
    intent: str  # "continue" | "branch"
    branch_title: str | None = None
    confidence: float = 0.0


class UsageRead(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_rub: float
    messages: int
    # Image generation (Part 2 metering): cumulative ledger sums. Both default to
    # 0 when no images were generated or the table predates the metering.
    image_cost_rub: float = 0.0
    image_count: int = 0
    # Server-side speech metering (cumulative ledger sums). TTS is metered by
    # characters synthesized, STT by whole seconds of recognized audio. All
    # default to 0 when no speech was metered for the user.
    tts_cost_rub: float = 0.0
    tts_characters: int = 0
    stt_cost_rub: float = 0.0
    stt_seconds: int = 0


class ContextUsageRead(BaseModel):
    """Estimated context-window fill for a chat's next model turn (Step 2.6.8)."""

    model: str
    used_tokens: int
    limit_tokens: int
    percent: float
    parts: dict[str, int]


class SearchHit(BaseModel):
    conversation_id: uuid.UUID
    conversation_title: str
    message_id: uuid.UUID
    role: Literal["user", "assistant"]
    snippet: str
    created_at: datetime


class SearchResponse(BaseModel):
    items: list[SearchHit]


class ModelRead(BaseModel):
    id: str
    name: str
    provider: str


class ModelList(BaseModel):
    default_model: str
    provider: str
    models: list[ModelRead]
    auto_routing: bool = False
