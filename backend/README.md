# Synchro backend

FastAPI orchestrator for the Synchro chat hub. Python 3.12+, async SQLAlchemy,
Alembic, PostgreSQL in production and SQLite for local tests.

## Local run

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000/api/docs`.

The first registered account becomes the owner. Registration of further accounts is
closed unless `SYNCHRO_ALLOW_REGISTRATION=true`.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m alembic upgrade head
```

## Environment

All settings use the `SYNCHRO_` prefix. See `.env.example`. In production,
`SYNCHRO_JWT_SECRET` must be changed from the development default. `SYNCHRO_AI_PROVIDER=mock`
works without a key; `openai_compatible` requires `SYNCHRO_AI_BASE_URL` and usually
`SYNCHRO_AI_API_KEY` (local Ollama/LM Studio may run without a key). Model prices come from
`SYNCHRO_AI_PRICES`; without it, `cost_rub` is recorded as zero.

## Structure

```
app/api/        thin routes + dependencies
app/services/   business logic, AI provider, memory, search
app/models/     SQLAlchemy tables
app/schemas/    Pydantic contracts
app/core/       config, database, security
alembic/        migrations
tests/          pytest suite
```
