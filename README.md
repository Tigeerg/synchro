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
frontend/   Веб-клиент (React + Vite + Tailwind) — появится в Шаге 1
agent/      Desktop-агент (Python + websockets) — появится в Шаге 3
docs/       Исходная документация и оценка проекта
```

## Документация

- `docs/01-plan.md` — исходный план реализации.
- `docs/02-skills.md` — спецификация скилов и ролей агентов.
- `docs/03-review-and-plan.md` — независимая оценка и уточнённый план.

## Быстрый старт (локально, бэкенд)

Требуется Python 3.12+.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows (PowerShell: .venv\Scripts\Activate.ps1)
pip install -e ".[dev]"
copy .env.example .env        # заполнить SECRET_KEY
uvicorn app.main:app --reload
```

Проверка: http://127.0.0.1:8000/docs и http://127.0.0.1:8000/api/v1/health

Для полного стека (PostgreSQL + Redis) локально нужен Docker Desktop, либо
развернуть на VDS через `docker compose up -d --build`.

## Развёртывание на VDS

```bash
# на сервере
git pull
cp backend/.env.example backend/.env   # заполнить секреты и DOMAIN
docker compose up -d --build
docker compose exec backend alembic upgrade head
```

Caddy автоматически получит HTTPS-сертификат для домена из `DOMAIN`.

## Статус

- [x] Шаг 0: каркас, конфиг, health, DB-подключение, Docker Compose.
- [ ] Шаг 0: регистрация, JWT-авторизация, роли.
- [ ] Шаг 1: прокси AITunnel, ключи устройств, веб-чат (MVP-1).
