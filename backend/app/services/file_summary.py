"""Per-file summarisation for large files (Step 3.1 "file session").

Each file is summarised once from its *anonymised* extracted text, sequentially
in chunks, and the compact summary is later injected into chat context instead
of the whole document. This keeps token limits from being consumed all at once
and avoids re-sending large documents on every message.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.config import Settings
from app.core.database import Database
from app.models.workspace import WorkspaceFile
from app.services.ai.base import ProviderMessage
from app.services.provider_resolution import resolve_user_provider

logger = logging.getLogger(__name__)

# Characters per summarisation pass, the final summary cap, and the overlap
# carried between hard-split pieces so a phrase is not cut in half.
SUMMARIZE_CHUNK = 6000
SUMMARY_MAX = 2000
OVERLAP = 300
# Files larger than this use the profile/default model instead of the cheap
# title model, so big documents get stronger summaries.
BIG_FILE_CHARS = 8000

_SYSTEM = (
    "Ты аккуратный помощник. Делай краткий структурированный конспект на русском: "
    "главное, факты, цифры, сроки, решения. Без воды и без выдумок."
)


def split_text(text: str, size: int = SUMMARIZE_CHUNK, overlap: int = OVERLAP) -> list[str]:
    """Split text into paragraphs-sized chunks of at most ``size`` characters.

    Long paragraphs are hard-split with ``overlap`` characters carried from the
    previous piece, so a sentence cut at the boundary is still whole in one of
    the chunks (and the summaries do not lose its tail).
    """
    text = text.strip()
    if not text:
        return []
    parts: list[str] = []
    buf = ""
    for paragraph in text.split("\n"):
        candidate = f"{buf}\n{paragraph}" if buf else paragraph
        if len(candidate) <= size:
            buf = candidate
            continue
        if buf:
            parts.append(buf)
            buf = ""
        if len(paragraph) > size:
            step = max(1, size - overlap)
            for start in range(0, len(paragraph), step):
                piece = paragraph[max(0, start - overlap) : start - overlap + size]
                if piece.strip():
                    parts.append(piece)
        else:
            buf = paragraph
    if buf:
        parts.append(buf)
    return [part for part in parts if part.strip()]


async def _summarize_once(provider, model: str, text: str, instruction: str) -> str:
    result = await provider.complete(
        [
            ProviderMessage(role="system", content=_SYSTEM),
            ProviderMessage(role="user", content=f"{instruction}\n\n{text}"),
        ],
        model,
    )
    return result.text.strip()


async def summarize_text(provider, model: str, text: str) -> str:
    """Summarise ``text`` sequentially, chunk by chunk, then reduce iteratively.

    Reduction groups all partial summaries (no tail truncation) and repeats until
    the combined text fits ``SUMMARY_MAX``, so long documents are not cut off.
    """
    chunks = split_text(text)
    if not chunks:
        return ""
    partials: list[str] = []
    for chunk in chunks:
        partials.append(
            await _summarize_once(provider, model, chunk, "Конспект фрагмента документа:")
        )
    combined = "\n".join(part for part in partials if part)

    rounds = 0
    while len(combined) > SUMMARY_MAX and rounds < 4:
        rounds += 1
        groups = split_text(combined, SUMMARIZE_CHUNK, overlap=0)
        if len(groups) <= 1:
            combined = await _summarize_once(
                provider,
                model,
                groups[0] if groups else combined,
                "Сведи конспект в один краткий итог:",
            )
            break
        reduced: list[str] = []
        for group in groups:
            reduced.append(await _summarize_once(provider, model, group, "Сократи конспект:"))
        combined = "\n".join(part for part in reduced if part)

    return combined[:SUMMARY_MAX].strip()


async def summarize_workspace_file(
    db: Database,
    settings: Settings,
    user_id,
    project_id,
    file_id,
) -> None:
    """Best-effort background summary of one file (never raises)."""
    async with db.session_factory() as session:
        row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.id == file_id,
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user_id,
            )
        )
        if row is None or row.extract_status != "ready" or not row.extracted_text:
            return

        resolved = await resolve_user_provider(session, settings, user_id)
        if resolved is None:
            row.summary_status = "skipped"
            row.summary_updated_at = datetime.now(UTC)
            await session.commit()
            return

        # Imported lazily to avoid a circular import with workspace_extract.
        from app.services.workspace_extract import build_extracted_text

        view = build_extracted_text(row)  # already anonymised
        text = view.text or ""
        if not text:
            row.summary_status = "skipped"
            row.summary_updated_at = datetime.now(UTC)
            await session.commit()
            return

        row.summary_status = "pending"
        row.summary_updated_at = datetime.now(UTC)
        await session.commit()

        model = settings.title_model or settings.default_model
        if len(text) > BIG_FILE_CHARS:
            # Large documents get the profile's (stronger) default model.
            model = resolved.default_model or settings.default_model
        try:
            summary = await summarize_text(resolved.provider, model, text)
        except Exception:  # noqa: BLE001 - summarisation must never crash the task
            logger.exception("file_summary_failed", extra={"file_id": str(file_id)})
            row.summary = None
            row.summary_status = "failed"
        else:
            row.summary = summary or None
            row.summary_status = "ready" if summary else "failed"
        row.summary_updated_at = datetime.now(UTC)
        await session.commit()
