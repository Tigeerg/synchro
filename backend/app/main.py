from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401 — регистрация метаданных для create_all/migrations
from app.api.router import api_router
from app.api.routes import proxy as proxy_routes
from app.core.config import settings
from app.core.db import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Dev-удобство: автосоздание таблиц. В проде таблицы создаются миграцией.
    if settings.auto_create_tables:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    # Здесь: подключение к Redis, стартовые проверки, фоновая инициализация.
    yield
    # Здесь: корректное закрытие ресурсов.


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router, prefix=settings.api_v1_prefix)
app.include_router(proxy_routes.router)


@app.get("/", tags=["meta"])
async def root() -> dict:
    return {
        "service": settings.app_name,
        "status": "ok",
        "docs": "/docs",
        "health": f"{settings.api_v1_prefix}/health",
    }


@app.get("/health", tags=["meta"])
async def root_health() -> dict:
    return {"status": "ok"}
