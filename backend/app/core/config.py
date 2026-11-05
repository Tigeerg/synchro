from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Приложение
    app_name: str = "Synchro"
    environment: str = "development"  # development | production
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # Безопасность
    secret_key: str = "dev-only-secret-change-me-in-production-32bytes"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 14
    jwt_algorithm: str = "HS256"
    registration_enabled: bool = True
    auto_create_tables: bool = True  # dev-удобство; в проде false + alembic upgrade head

    # БД
    # Дефолт — SQLite (нулевая настройка для локальной разработки).
    # На VDS переопределяется на postgresql+asyncpg://... через .env / docker-compose.
    database_url: str = "sqlite+aiosqlite:///./dev.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # AITunnel
    aitunnel_base_url: str = "https://api.aitunnel.ru/v1"
    aitunnel_api_key: str | None = None

    # CORS
    cors_origins: list[str] = ["http://localhost:5173"]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
