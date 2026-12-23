from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class UserSkill(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user-imported ``SKILL.md`` bound to a role (skills-platform plan, S2).

    ``instruction_body`` is the user's own text (an overlay appended server-side),
    so it is not commercial content and may be read back by the owner. Only at
    most one of ``role_key`` (a catalog agent) / ``user_role_key`` (a user role)
    targets this skill; the overlay is injected for chats running that agent.
    ``tool_allowlist`` bounds the tool set that may run for that agent regardless
    of the prompt text (server-side, prompt-independent gate in the tool loop).
    """

    __tablename__ = "user_skills"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The markdown body that becomes the system-prompt overlay when bound.
    instruction_body: Mapped[str] = mapped_column(Text, nullable=False)
    # Progressive-disclosure resources: {"references/x.md": "...",
    # "scripts/run.py": "...", "assets/template.txt": "..."} read on demand via
    # the read_skill_resource tool instead of bloating every prompt.
    resources: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    role_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_role_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Catalog skill keys allowed to run for the bound agent; null/empty = no
    # extra restriction.
    tool_allowlist: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # S4 (skills-platform plan, Part J): executors declared by the user skill.
    # A user/community code skill that sets ``["device"]`` is forwarded to an
    # online device's ``skill.run`` sandbox instead of the server; null/empty
    # preserves default (server) behavior and never routes to a device.
    executors: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    user: Mapped[User] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_user_skills_user_key"),
        Index("ix_user_skills_user_updated", "user_id", "updated_at"),
    )
