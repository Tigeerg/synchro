# Changelog

Формат — [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/),
версии — [SemVer](https://semver.org/lang/ru/).

## [0.2.0] - 2026-11-05

### Добавлено
- MVP-1: регистрация и вход (JWT access+refresh), роли `admin`/`user`, audit-лог.
- OpenAI-совместимый прокси AITunnel (`/v1/chat/completions`, `/v1/models`) с ключами
  устройств и SSE-стримингом.
- Ключи устройств: создание, список, отзыв; в БД хранится только sha256-хэш.
- Чат с историей, выбором модели и стримингом ответа.
- Каталог моделей `/api/v1/models` и логирование расхода (`usage_log`, `cost_rub`).
- Провайдер LLM: AITunnel при наличии ключа, иначе mock-заглушка.
- Веб-клиент: вход/регистрация, чат, панель ключей (React + Vite + TypeScript + Tailwind).
- Docker Compose: PostgreSQL+pgvector, Redis, бэкенд, фронтенд (nginx), Caddy.
- Документы процесса: устав, архитектура, план, протокол агентов, стандарты, роли, версии.

### Безопасность
- Пароли — argon2; ключи устройств — хэш; запросы скоупятся по `user_id`.

## [0.1.0] - 2026-11-05

### Добавлено
- Каркас бэкенда: FastAPI, конфиг (pydantic-settings), health, async SQLAlchemy, Alembic.
- Первая миграция схемы; тесты health; Docker Compose и Caddy.
