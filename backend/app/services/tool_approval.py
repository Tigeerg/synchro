"""Server-issued approval for confirm-gated tool calls.

The model controls tool arguments, so a ``confirm: true`` value inside them is
**not** user consent. Consent is a server-side object issued only by the UI
resolution endpoint after the owner approves a stored :class:`PendingTool`.
An approval is bound to one user, one conversation, one skill and the exact
arguments (a digest); it cannot be re-used for another action, another user or
changed arguments.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

# Legacy argument name models still send. It is accepted for compatibility but
# never treated as consent and never forwarded to handlers as a user claim.
CONSENT_KEY = "confirm"


def action_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Arguments without the model-supplied consent flag."""
    return {key: value for key, value in arguments.items() if key != CONSENT_KEY}


def arguments_digest(arguments: dict[str, Any]) -> str:
    """Stable digest of what will actually run (order-independent)."""
    canonical = json.dumps(
        action_arguments(arguments),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ToolApproval:
    """Proof that the owner approved one concrete tool action."""

    user_id: uuid.UUID
    conversation_id: uuid.UUID
    skill_key: str
    arguments_digest: str

    @classmethod
    def issue(
        cls,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        skill_key: str,
        arguments: dict[str, Any],
    ) -> ToolApproval:
        return cls(
            user_id=user_id,
            conversation_id=conversation_id,
            skill_key=skill_key,
            arguments_digest=arguments_digest(arguments),
        )

    def matches(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        skill_key: str,
        arguments: dict[str, Any],
    ) -> bool:
        return (
            self.user_id == user_id
            and self.conversation_id == conversation_id
            and self.skill_key == skill_key
            and self.arguments_digest == arguments_digest(arguments)
        )
