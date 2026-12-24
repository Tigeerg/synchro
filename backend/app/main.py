from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.api.router import api_router
from app.catalog.loader import load_agents, load_presets
from app.core.config import Settings, get_settings
from app.core.database import Database
from app.core.logging import configure_logging, request_id_context
from app.core.rate_limit import InMemoryRateLimiter
from app.services.ai.factory import create_provider
from app.services.errors import QuotaExceededError, RateLimitError, ServiceError
from app.services.flow import run_flow_cleanup_loop
from app.services.health_status import health_payload, resolve_provider_source
from app.services.pending_tools import mark_orphaned_executing

configure_logging()
logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    app_settings.validate_for_startup()
    database = Database(app_settings)
    provider = create_provider(app_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Load the read-only catalog eagerly so a broken YAML stops startup
        # instead of surfacing as a 500 on the first /presets request.
        presets = load_presets()
        agents = load_agents()
        logger.info("catalog_loaded", extra={"presets": len(presets), "agents": len(agents)})

        # A single backend process owns executions: any `executing` row found at
        # startup belongs to a previous (crashed) process. Its outcome is unknown
        # and must not be retried automatically.
        async with database.session_factory() as session:
            orphaned = await mark_orphaned_executing(session)
            await session.commit()
        if orphaned:
            logger.warning("pending_tool_orphans_marked_unknown", extra={"count": orphaned})

        # The execution journal has the same single-process rule: a run left in
        # `running` belongs to a dead process, its outcome is unknown and it is
        # never retried automatically. Off by default, so this is a no-op then.
        if app_settings.agent_journal_enabled:
            from app.services.agent_journal import reconcile_orphaned_runs

            async with database.session_factory() as session:
                runs, calls = await reconcile_orphaned_runs(session)
                await session.commit()
            if runs or calls:
                logger.warning(
                    "agent_journal_orphans_marked_unknown",
                    extra={"runs": runs, "calls": calls},
                )

        # Periodic safe cleanup of Flow chat memory (BUG-005, variant A). Started
        # only when enabled; cancelled on shutdown so the loop never outlives the
        # app or the DB engine.
        flow_cleanup_task: asyncio.Task | None = None
        if app_settings.flow_cleanup_enabled:
            flow_cleanup_task = asyncio.create_task(
                run_flow_cleanup_loop(database, app_settings),
                name="flow_cleanup",
            )
            logger.info(
                "flow_cleanup_started",
                extra={
                    "interval_seconds": app_settings.flow_cleanup_interval_seconds,
                    "initial_delay_seconds": app_settings.flow_cleanup_initial_delay_seconds,
                },
            )

        # Durable turn executor (Stage 2.1). Off by default; requires the journal
        # so a run can be observed. Stale claims from a dead process are requeued
        # on startup before the loop begins.
        queue_task: asyncio.Task | None = None
        if app_settings.agent_message_queue_enabled:
            workers = os.environ.get("UVICORN_WORKERS") or os.environ.get("WEB_CONCURRENCY")
            try:
                if workers is not None and int(workers) > 1:
                    raise RuntimeError(
                        "the durable turn queue requires a single backend process; "
                        "unset UVICORN_WORKERS/WEB_CONCURRENCY or disable "
                        "SYNCHRO_AGENT_MESSAGE_QUEUE_ENABLED"
                    )
            except ValueError:
                pass
            from app.services import agent_queue

            async with database.session_factory() as session:
                requeued = await agent_queue.reconcile_stale_queue(session, app_settings)
            if requeued:
                logger.warning("agent_queue_stale_requeued", extra={"count": requeued})
            queue_task = asyncio.create_task(
                agent_queue.run_loop(database, app_settings, provider),
                name="agent_queue",
            )
            logger.info("agent_queue_started")

        # Scheduled / repeating prompts (Stage 7). Only useful with the durable
        # queue, which executes the enqueued turn.
        automation_task: asyncio.Task | None = None
        if app_settings.automation_enabled and app_settings.agent_message_queue_enabled:
            from app.services.automations import run_scheduler_loop

            automation_task = asyncio.create_task(
                run_scheduler_loop(database, app_settings, provider),
                name="automations",
            )
            logger.info("automation_scheduler_started")

        # One best-effort reconciliation pass for files stuck in
        # "pending"/"extracting" (BUG-019): a lost job or crashed summary must
        # not leave files stuck forever. Run it in the background, never awaited
        # in lifespan: parsing + LLM summaries can take minutes and would keep
        # uvicorn from accepting /health (deploy healthcheck failure).
        from app.services.workspace_extract import run_reconcile_guarded

        reconcile_task = asyncio.create_task(
            run_reconcile_guarded(database, app_settings, limit=20, reason="startup"),
            name="startup_reconcile",
        )
        logger.info("startup_reconcile_scheduled")

        # Warm the optional models.dev catalog in the background: the first
        # /context or chat request would otherwise block up to 5-7 s on a cold
        # external fetch before resolving the context window.
        from app.services.models_catalog import warm_models_catalog

        models_warm_task = asyncio.create_task(warm_models_catalog(), name="models_catalog_warm")
        logger.info("models_catalog_warm_scheduled")

        yield
        if reconcile_task is not None:
            reconcile_task.cancel()
            try:
                await reconcile_task
            except asyncio.CancelledError:
                pass
        models_warm_task.cancel()
        try:
            await models_warm_task
        except asyncio.CancelledError:
            pass
        if flow_cleanup_task is not None:
            flow_cleanup_task.cancel()
            try:
                await flow_cleanup_task
            except asyncio.CancelledError:
                pass
        if queue_task is not None:
            queue_task.cancel()
            try:
                await queue_task
            except asyncio.CancelledError:
                pass
        if automation_task is not None:
            automation_task.cancel()
            try:
                await automation_task
            except asyncio.CancelledError:
                pass
        from app.services.workspace_extract import cancel_scheduled_extractions

        await cancel_scheduled_extractions()
        from app.services.doc_embeddings import cancel_scheduled_embeddings

        await cancel_scheduled_embeddings()
        await database.dispose()

    app = FastAPI(
        version=app_settings.version,
        lifespan=lifespan,
        docs_url="/api/docs" if not app_settings.is_production else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if not app_settings.is_production else None,
    )
    app.state.settings = app_settings
    app.state.db = database
    app.state.provider = provider
    app.state.rate_limiter = InMemoryRateLimiter(
        max_attempts=app_settings.auth_rate_limit_attempts,
        window_seconds=app_settings.auth_rate_limit_window_seconds,
    )
    app.state.doc_rate_limiter = InMemoryRateLimiter(
        max_attempts=app_settings.doc_rate_limit_attempts,
        window_seconds=app_settings.doc_rate_limit_window_seconds,
    )
    # Optional injectable httpx transport for OAuth provider calls. None means
    # the default network transport; tests inject httpx.MockTransport here.
    app.state.oauth_transport = None

    # Optional injectable httpx transport for the AITunnel billing fetch. None
    # means the default network transport; tests inject httpx.MockTransport.
    app.state.provider_billing_transport = None

    # Live agent WebSocket connections keyed by str(device_id) -> set.
    app.state.agent_connections: dict[str, set] = {}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_context.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            logger.info(
                "request_completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            request_id_context.reset(token)

    @app.exception_handler(RateLimitError)
    async def rate_limit_error_handler(_: Request, exc: RateLimitError) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": exc.message, "code": exc.code},
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(QuotaExceededError)
    async def quota_exceeded_error_handler(_: Request, exc: QuotaExceededError) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": exc.message, "code": exc.code},
        )

    @app.exception_handler(ServiceError)
    async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

    @app.get("/health", tags=["health"])
    async def root_health(
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> dict[str, str]:
        provider, source = await resolve_provider_source(session, app_settings)
        return health_payload(app_settings, provider=provider, provider_source=source)

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
