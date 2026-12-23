"""Per-file summarisation for large files (Step 3.1 "file session").

Each file is summarised once from its *anonymised* extracted text, sequentially
in chunks, and the compact summary is later injected into chat context instead
of the whole document. This keeps token limits from being consumed all at once
and avoids re-sending large documents on every message.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.core.config import Settings
from app.core.database import Database
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.services.ai.base import ProviderMessage
from app.services.provider_resolution import resolve_user_provider
from app.services.usage_accrual import add_aux_usage

logger = logging.getLogger(__name__)

# Characters per summarisation pass, the final summary cap, and the overlap
# carried between hard-split pieces so a phrase is not cut in half.
SUMMARIZE_CHUNK = 6000
SUMMARY_MAX = 2000
OVERLAP = 300

_SYSTEM = (
    "Ты — аналитик документов (subagent). Разбираешь один файл за проход и делаешь "
    "структурированный конспект на русском: тип документа и о чём он; ключевые факты, "
    "цифры, суммы, даты и сроки; стороны/участники; принятые решения и обязательства; "
    "риски и спорные места; что можно попросить сделать дальше. Для таблиц обязательно "
    "перечисли листы/разделы и ключевые итоги. Без воды и без выдумок: если данных нет — "
    "не придумывай."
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


async def _summarize_once(
    provider,
    model: str,
    text: str,
    instruction: str,
    usage_out: list[tuple[int, int, float]] | None = None,
) -> str:
    result = await provider.complete(
        [
            ProviderMessage(role="system", content=_SYSTEM),
            ProviderMessage(role="user", content=f"{instruction}\n\n{text}"),
        ],
        model,
    )
    if usage_out is not None:
        usage_out.append((result.input_tokens, result.output_tokens, float(result.cost_rub)))
    return result.text.strip()


async def summarize_text(
    provider,
    model: str,
    text: str,
    usage_out: list[tuple[int, int, float]] | None = None,
) -> str:
    """Summarise ``text`` sequentially, chunk by chunk, then reduce iteratively.

    Reduction groups all partial summaries (no tail truncation) and repeats until
    the combined text fits ``SUMMARY_MAX``, so long documents are not cut off.
    Optional ``usage_out`` collects ``(input_tokens, output_tokens, cost_rub)``
    of every LLM round so callers can meter the real spend (BUG-025).
    """
    chunks = split_text(text)
    if not chunks:
        return ""
    partials: list[str] = []
    for chunk in chunks:
        partials.append(
            await _summarize_once(
                provider, model, chunk, "Конспект фрагмента документа:", usage_out
            )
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
                usage_out,
            )
            break
        reduced: list[str] = []
        for group in groups:
            reduced.append(
                await _summarize_once(provider, model, group, "Сократи конспект:", usage_out)
            )
        combined = "\n".join(part for part in reduced if part)

    return combined[:SUMMARY_MAX].strip()


async def summarize_workspace_file(
    db: Database,
    settings: Settings,
    user_id,
    project_id,
    file_id,
    *,
    reclaim_extracting: bool = False,
) -> str | None:
    """Best-effort background summary of one file (never raises).

    Returns the resulting ``summary_status`` (``ready``/``failed``/``skipped``)
    or ``None`` if the file is not eligible or was already claimed. Claims the
    file atomically (BUG-019) so the upload path and reconciliation never run two
    summaries for the same file at once; also lets a ``failed`` summary be retried.

    The LLM calls run with the database session closed: a multi-chunk document
    summary can take minutes and must not hold a pool connection (which
    previously froze the whole backend when several uploads were summarised at
    once). The result is persisted in a fresh short session.
    """
    claimable = ["none", "pending", "failed"]
    if reclaim_extracting:
        claimable.append("extracting")
    async with db.session_factory() as session:
        row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.id == file_id,
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user_id,
            )
        )
        if row is None or row.extract_status != "ready" or not row.extracted_text:
            return None

        # Atomic claim: only one caller moves the row out of none/pending/failed,
        # so concurrent runs (upload task vs reconciliation) never double-summarise.
        claimed = await session.execute(
            update(WorkspaceFile)
            .where(
                WorkspaceFile.id == file_id,
                WorkspaceFile.summary_status.in_(claimable),
            )
            .values(summary_status="extracting", summary_updated_at=datetime.now(UTC))
        )
        await session.commit()
        if claimed.rowcount == 0:
            return None
        row = await session.scalar(
            select(WorkspaceFile).where(
                WorkspaceFile.id == file_id,
                WorkspaceFile.project_id == project_id,
                WorkspaceFile.user_id == user_id,
            )
        )
        if row is None or row.extract_status != "ready" or not row.extracted_text:
            return None

        resolved = await resolve_user_provider(session, settings, user_id)
        if resolved is None:
            row.summary_status = "skipped"
            row.summary_updated_at = datetime.now(UTC)
            await session.commit()
            return "skipped"

        # Imported lazily to avoid a circular import with workspace_extract.
        from app.services.workspace_extract import build_extracted_text

        view = build_extracted_text(row)  # already anonymised
        text = view.text or ""
        if not text:
            row.summary_status = "skipped"
            row.summary_updated_at = datetime.now(UTC)
            await session.commit()
            return "skipped"
        model = settings.file_summary_model or resolved.default_model or settings.default_model
        provider = resolved.provider

    # Session closed before the (potentially long) LLM summary calls.
    usage_out: list[tuple[int, int, float]] = []
    failed = False
    summary = ""
    try:
        summary = await summarize_text(provider, model, text, usage_out=usage_out)
    except Exception:  # noqa: BLE001 - summarisation must never crash the task
        failed = True
        logger.exception("file_summary_failed", extra={"file_id": str(file_id)})

    async with db.session_factory() as session:
        row = await session.get(WorkspaceFile, file_id)
        if row is None:
            return None
        if failed:
            row.summary = None
            row.summary_status = "failed"
        else:
            row.summary = summary or None
            row.summary_status = "ready" if summary else "failed"
            if usage_out:
                owner = await session.get(User, user_id)
                if owner is not None:
                    add_aux_usage(
                        session,
                        owner,
                        kind="summary",
                        input_tokens=sum(item[0] for item in usage_out),
                        output_tokens=sum(item[1] for item in usage_out),
                        cost_rub=sum(item[2] for item in usage_out),
                    )
        row.summary_updated_at = datetime.now(UTC)
        await session.commit()
        return row.summary_status
