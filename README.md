# Synchro — личная AI-платформа

Собственный сервис, объединяющий: чаты с внешними LLM через агрегатор AITunnel,
управление проектами с пресетами и агентами, работу с документами, удалённое
исполнение задач на домашнем ПК (сборка, офисные и профессиональные приложения),
хранение истории и файлов на своём сервере с разграничением доступа и обезличиванием
данных перед отправкой во внешние ИИ.

**Принцип:** сервер — только оркестрация и хранение; тяжёлые операции (компиляция,
офисный софт, OCR) — на агентах устройств пользователя.

## Структура

```
backend/    FastAPI-оркестратор (Python 3.12, async SQLAlchemy + Alembic)
frontend/   Веб-клиент (React + Vite + TypeScript + Tailwind)
agent/      Desktop-агент (Python + websockets) — появится в Шаге 3
docs/       Исходная документация и оценка проекта
```

## Документация

- `docs/01-plan.md` — исходный план реализации.
- `docs/02-skills.md` — спецификация скилов и ролей агентов.
- `docs/03-review-and-plan.md` — независимая оценка и уточнённый план.

## Что уже реализовано (MVP-1)

- **Авторизация:** регистрация, вход, refresh-токены (JWT access+refresh), роли
  (`admin`/`user`, первый пользователь — админ), отключение регистрации флагом.
- **Прокси AITunnel:** OpenAI-совместимый `/v1/chat/completions` + `/v1/models`
  с аутентификацией ключом устройства (`sk-dev-...`); SSE-стриминг; логирование
  usage (токены + `cost_rub`).
- **Ключи устройств:** создание/список/отзыв, ключ показывается один раз (в БД — sha256).
- **Чат:** переписки с историей, стриминг ответа, выбор модели.
- **Модели:** каталог `/api/v1/models` (статические id + ориентировочные цены).
- **Провайдер LLM:** реальный AITunnel при наличии `AITUNNEL_API_KEY`, иначе mock-заглушка.

## Локальный запуск (разработка)

Требуется Python 3.12+ и Node 18+.

### Бэкенд

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate   |  macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env        # (Windows) / cp .env.example .env  — заполнить SECRET_KEY
uvicorn app.main:app --reload
```

Проверка: http://127.0.0.1:8000/docs и http://127.0.0.1:8000/api/v1/health

По умолчанию БД — SQLite (`dev.db`), таблицы создаются автоматически (dev-режим).
Тесты:

```bash
pytest -q
```

### Фронтенд

```bash
cd frontend
npm install
npm run dev
```

Открой http://localhost:5173 — Vite проксирует `/api` и `/v1` на бэкенд (8000).

## Подключение реального AITunnel

В `backend/.env` задай ключ и перезапусти бэкенд:

```
AITUNNEL_BASE_URL=https://api.aitunnel.ru/v1
AITUNNEL_API_KEY=sk-aitunnel-xxx
```

## Развёртывание на VDS (Docker Compose)

```bash
# на сервере
git clone <repo> && cd <repo>
cp backend/.env.example backend/.env   # заполнить SECRET_KEY, DOMAIN, AITUNNEL_API_KEY
docker compose up -d --build
docker compose exec backend alembic upgrade head
```

- Caddy автоматически получит HTTPS-сертификат для домена из `DOMAIN`.
- Nginx-контейнер отдаёт фронтенд и проксирует `/api`, `/v1` на бэкенд.
- PostgreSQL + pgvector, Redis, бэкенд, фронтенд, Caddy — поднимаются одним compose.
- В проде таблицы создаются миграцией (`AUTO_CREATE_TABLES=false`).

После первого входа отключи публичную регистрацию: `REGISTRATION_ENABLED=false`.

## Статус

- [x] Шаг 0: каркас, авторизация (JWT + роли), audit-лог, Docker Compose.
- [x] Шаг 1: прокси AITunnel, ключи устройств, веб-чат, стриминг, usage-лог (MVP-1).
- [ ] Шаг 2: проекты, пресеты, скилы, агенты.
- [ ] Шаг 3: desktop-агент (удалённое исполнение на ПК).
- [ ] Шаг 3.5: документы (RAG + правки) и обезличивание.
- [ ] Шаг 4: ключница и статистика расхода.
- [ ] Шаг 5: управление приложениями на ПК.
- [ ] Шаг 6: PWA/нативные клиенты.
