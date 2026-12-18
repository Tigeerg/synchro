"""CLI: backfill embeddings for document chunks (RAG step 5.4b).

Run from ``backend/``:

    python -m app.embed_documents [--limit N]

Selects chunks without a current embedding for ``SYNCHRO_EMBEDDINGS_MODEL`` in a
stable order, embeds them in batches and prints counters
``found=... embedded=... failed=... batches=...``. A repeated run skips already
embedded chunks; when the model changes they are recalculated. If embeddings are
not configured the CLI prints a clear message and exits successfully.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import Settings, get_settings
from app.core.database import Database
from app.services.doc_embeddings import EmbedResult, embed_pending_chunks
from app.services.embeddings import (
    NOT_CONFIGURED_MESSAGE,
    EmbeddingError,
    embeddings_ready,
)

logger = logging.getLogger(__name__)


async def embed_documents(
    db: Database,
    settings: Settings,
    limit: int | None = None,
) -> EmbedResult:
    """Embed pending document chunks; graceful when embeddings are not configured."""
    if not embeddings_ready(settings):
        logger.info("embed_documents_not_configured")
        return EmbedResult(errors=[NOT_CONFIGURED_MESSAGE])
    try:
        return await embed_pending_chunks(db, settings, limit=limit)
    except EmbeddingError as exc:
        message = str(exc) or "ошибка эмбеддингов"
        logger.warning("embed_documents_failed", extra={"error": message})
        return EmbedResult(errors=[message])


async def _run(limit: int | None) -> EmbedResult:
    settings = get_settings()
    database = Database(settings)
    try:
        if settings.database_url.startswith("sqlite"):
            await database.create_all()
        result = await embed_documents(database, settings, limit=limit)
        if not embeddings_ready(settings):
            print(
                "эмбеддинги не настроены: задайте SYNCHRO_EMBEDDINGS_MODEL "
                "(и base URL/ключ при необходимости)"
            )
        else:
            for error in result.errors:
                print(f"ошибка: {error}")
        print(
            " ".join(
                [
                    f"found={result.chunks_found}",
                    f"embedded={result.embedded}",
                    f"failed={result.failed}",
                    f"batches={result.batches}",
                ]
            )
        )
        return result
    finally:
        await database.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Backfill embeddings for document chunks.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="maximum number of chunks to process in this pass (default: all)",
    )
    args = parser.parse_args()
    asyncio.run(_run(args.limit))


if __name__ == "__main__":
    main()
