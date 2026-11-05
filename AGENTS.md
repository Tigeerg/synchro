# Agents

Правила для любого ИИ-агента в этом репозитории. Читай эти файлы до правки кода.

## Проект (для владельца и ИИ)

- [docs/charter.md](docs/charter.md) — устав: цели, не-цели, принципы, риски.
- [docs/architecture.md](docs/architecture.md) — архитектура простыми словами и ADR.
- [docs/stack.md](docs/stack.md) — стек: готовое / расширяем / пишем сами.
- [docs/roadmap.md](docs/roadmap.md) — план фаз и вех.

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

Код ещё не создан: репозиторий содержит только документацию. Прототип MVP-1 удалён,
реализация начнётся с чистого листа по утверждённому плану.

## Как разговаривать с распорядителем

По `docs/process/workflow.md`, раздел 0.3: блоки **Коротко**, **Что это значит**,
**Нужно от вас**, статус. Термины расшифровывать при первом употреблении (раздел 0.2).

Любое изменение кода и архитектуры требует обновления затронутой документации,
`CHANGELOG.md` и `VERSION` в том же коммите.

## Структура (план)

```
backend/    FastAPI-оркестратор — будет создан
frontend/   Веб-клиент / PWA — будет создан
agent/      Desktop-агент — Шаг 3
docs/       charter, architecture, roadmap, process, archive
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
