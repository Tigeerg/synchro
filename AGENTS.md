# Agents

Правила для любого ИИ-агента в этом репозитории. Читай эти файлы до правки кода.

## Проект (для владельца и ИИ)

- [docs/charter.md](docs/charter.md) — устав: цели, не-цели, принципы, риски.
- [docs/architecture.md](docs/architecture.md) — архитектура простыми словами, стек и ADR.
- [docs/roadmap.md](docs/roadmap.md) — план фаз и вех (включая стек по фазам).
- [docs/api-contract.md](docs/api-contract.md) — замороженный контракт API для параллельной
  работы бэкенда и фронтенда.
- [docs/operations.md](docs/operations.md) — запуск, доступ, обновление и резервные копии
  на сервере.
- [docs/step-2-design.md](docs/step-2-design.md) — контракт Шага 2.1: проекты, пресеты,
  роли.
- [docs/step-2.2-design.md](docs/step-2.2-design.md) — контракт Шага 2.2: скилы и вызов
  инструментов.
- [docs/step-2.4-design.md](docs/step-2.4-design.md) — контракт Шага 2.4: профили API и
  шифрование ключей.
- [docs/step-2.5-design.md](docs/step-2.5-design.md) — контракт Шага 2.5: режим «Флоу»,
  короткая память, голос и перенос в проект.
- [docs/step-2.6-design.md](docs/step-2.6-design.md) — контракт Шага 2.6: плоский сайдбар,
  пресеты, проекты-фильтры и тематические чаты.
- [docs/design-system.md](docs/design-system.md) — темы, светлая палитра и доступность.
- [docs/performance.md](docs/performance.md) — измерения, узкие места и план ускорения.

## Процесс работы (`docs/process/`)

- [workflow.md](docs/process/workflow.md) — роли, иерархия, цикл задачи (TDD), ворота
  G0–G7, форматы передач и правила общения.
- [roles.md](docs/process/roles.md) — шпаргалка по ролям и словарь терминов.
- [standards.md](docs/process/standards.md) — стандарты кода, данных, безопасности, git.
- [versioning.md](docs/process/versioning.md) — версии, журнал, обязательные проверки.

## История (`docs/archive/`)

- [plan.md](docs/archive/plan.md) — исходный план реализации.
- [skills.md](docs/archive/skills.md) — исходная спецификация скилов и ролей.
- [review.md](docs/archive/review.md) — независимая оценка и уточнения.

## Служебное

- [TODO.md](TODO.md) — техдолг.
- [`.opencode/skills/`](.opencode/skills/) — ролевые скилы, загружаются по точному id.
- [`.opencode/agents/`](.opencode/agents/) — профили: `lead` (PM + Архитектор, единственная
  точка входа), `builder` (Бэкенд + Агент/LLM), `product-ux` (Фронтенд), `verifier`
  (Тестировщик + Ревьюер + Безопасность). Субагентов вызывает только `lead`.

## Текущее состояние

Stage 1 (фундамент + единый хаб чатов) реализован и развёрнут: `backend/` (FastAPI,
async SQLAlchemy, Alembic, JWT, ротация refresh, стриминг, память, поиск, теги, учёт),
`frontend/` (React/Vite/TS/PWA), Docker Compose, тесты и скрипты эксплуатации.
Проверки зелёные, smoke-тест и UI на сервере пройдены. Сейчас работает демо-провайдер
`mock`; для реальных моделей нужны base URL и ключ любого OpenAI-compatible провайдера
(AITunnel, OpenRouter, Ollama и др.) либо ключ Gemini/Anthropic для прямых адаптеров.
В интерфейсе работает выбор языка RU/EN с синхронизацией через профиль. Этапы 1.7
(прямые API Gemini/Anthropic) и 1.8 (язык) готовы; живая проверка провайдеров ждёт ключ.
Этап 1.6 (вход через Яндекс ID/VK ID) отложен до выделенного IP и домена. Шаг 2.1
(проекты, 12 пресетов, 16 ролей) реализован и принят. Шаг 2.2 (скилы и вызов инструментов)
реализован: безопасные действия, журнал `tool_runs`, события в чате. Шаг 2.4 (несколько
API-провайдеров с зашифрованными ключами) реализован. Шаг 2.5 «Флоу» (короткая память,
голос, перенос в проект) реализован. Шаг 2.6 (плоский сайдбар, пресеты, проекты-фильтры,
тематические чаты) реализован. Следующий шаг — 2.7 workspace проекта (файлы, код,
правила, проводник, расходы).

## Как разговаривать с распорядителем

По `docs/process/workflow.md`, раздел 0.3: блоки **Коротко**, **Что это значит**,
**Нужно от вас**, статус. Термины расшифровывать при первом употреблении (раздел 0.2).

Любое изменение кода и архитектуры требует обновления затронутой документации,
`CHANGELOG.md` и `VERSION` в том же коммите.

## Структура

```
backend/    FastAPI-оркестратор, async SQLAlchemy, Alembic, тесты
frontend/   React + Vite + TypeScript + Tailwind, PWA
agent/      Desktop-агент — Шаг 3 (ещё не создан)
docs/       charter, architecture, roadmap, process, archive, API, эксплуатация
scripts/    деплой, smoke-тест, резервное копирование
.opencode/  Агенты, скилы, конфиг OpenCode
```

## Команды (появятся вместе с кодом)

Бэкенд:
```
cd backend
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m alembic upgrade head
uvicorn app.main:app --reload
```

Фронтенд:
```
cd frontend
npm run typecheck
npm run build
npm run dev
```

Полный набор и порядок — `docs/process/versioning.md`, раздел 5.

## Правила

- Язык кода, комментариев, имён и коммитов — английский; документация и общение — русский.
- Одна задача — один владелец файла; свою правку не ревьюит и не принимает автор.
- Не оставляй сломанное состояние; перед рискованным — ветка.
- Секреты — только в `.env`/ключнице, никогда в коде и git.
- `git push` и деплой — только по прямой команде распорядителя.
