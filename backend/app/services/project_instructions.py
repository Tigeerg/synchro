"""Project instruction files: discover AGENTS.md / CLAUDE.md in the workspace.

Stage 6.3. The project's own ``instructions`` field stays canonical; this adds
files the team uploaded to the project (``AGENTS.md``, ``CLAUDE.md``) with a scope
label (their folder), so nested areas can carry their own rules. Bounded by the
same character budget as project rules.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workspace import WorkspaceFile
from app.services.workspace import current_version_condition

INSTRUCTION_FILENAMES = frozenset({"agents.md", "claude.md"})
INSTRUCTIONS_HEADER = "Инструкции из файлов проекта (AGENTS.md / CLAUDE.md):"


async def collect_instruction_files(
    session: AsyncSession, project_id: uuid.UUID
) -> list[tuple[str, str]]:
    """Return ``(scope, text)`` for instruction files, ordered by path."""
    rows = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(
                WorkspaceFile.project_id == project_id,
                current_version_condition(),
            )
            .order_by(WorkspaceFile.path.asc())
        )
    )
    found: list[tuple[str, str]] = []
    for row in rows:
        if row.name.lower() not in INSTRUCTION_FILENAMES:
            continue
        text = (row.extracted_text or row.anonymized_text or "").strip()
        if not text:
            continue
        scope = "/".join(row.path.split("/")[:-1])
        found.append((scope, text))
    return found


def render_instruction_block(files: list[tuple[str, str]], limit: int) -> str:
    """Render discovered instruction files within ``limit`` characters."""
    if limit <= 0 or not files:
        return ""
    blocks: list[str] = []
    used = 0
    for scope, text in files:
        label = f"[область: {scope}]" if scope else "[корень проекта]"
        block = f"{label}\n{text}"
        if used + len(block) > limit:
            break
        blocks.append(block)
        used += len(block) + 2
    if not blocks:
        return ""
    return INSTRUCTIONS_HEADER + "\n\n" + "\n\n".join(blocks)
