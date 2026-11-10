from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import DeviceKey


class AgentTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A queued shell task for a connected agent device (Step 3 protocol).

    The server stores and forwards tasks; it never executes them. ``argv`` is
    a JSON list (never a shell string) so the agent can run it without shell
    injection. ``cwd`` is a relative path inside the agent's root only.
    """

    __tablename__ = "agent_tasks"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("device_keys.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="run")
    argv: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    cwd: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # kind == "mcp": the tool name and argument object forwarded to the agent's
    # MCP stdio bridge (Step 3.1). NULL for ordinary shell (run) tasks.
    tool: Mapped[str | None] = mapped_column(String(120), nullable=True)
    arguments: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    device: Mapped[DeviceKey] = relationship(lazy="raise")
