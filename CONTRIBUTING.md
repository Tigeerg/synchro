# Участие в разработке Synchro

Спасибо за интерес к проекту! Synchro развивается открыто, и мы рады идеям,
баг-репортам и pull request'ам.

## С чего начать

1. Прочитайте [`README.md`](README.md) и [`AGENTS.md`](AGENTS.md) — в AGENTS.md
   описаны архитектурные правила, команды проверок и требования к документации.
2. Для крупной задачи сначала откройте issue и опишите цель, границы и ожидаемое
   поведение — так проще согласовать подход до кода.
3. Мелкие исправления (опечатки, тесты, документация, очевидные баги) можно
   присылать сразу pull request'ом.

## Локальная разработка

Требования: Python 3.12+, Node.js 20+, для настольного клиента — Rust (stable).

```powershell
# backend
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# frontend (в отдельном окне)
cd frontend
npm.cmd install
npm.cmd run dev
```

API будет доступен на `http://127.0.0.1:8000`, интерфейс — на
`http://localhost:5173`. Первый зарегистрированный аккаунт становится владельцем.

## Проверки перед pull request

```powershell
# backend
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .

# frontend
cd frontend
npm.cmd run typecheck
npm.cmd run build

# desktop (если менялся настольный клиент/агент)
cd desktop
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

Полный набор и порядок проверок — в
[`docs/09-process/versioning.md`](docs/09-process/versioning.md).

## Правила изменений

- Одна задача — один осмысленный набор изменений; не смешивайте рефакторинг,
  новую функцию и исправление бага в одном PR без необходимости.
- Код, комментарии, имена и сообщения коммитов — на английском; документация и
  общение — на русском.
- Новое поведение сопровождайте тестами. Исправление бага — тестом, который
  воспроизводит баг до исправления.
- При изменении API, архитектуры, каталога ролей/пресетов или настроек обновите
  затронутые документы (см. матрицу «код → документы» в `AGENTS.md`).
- Для изменений функциональности обновите `CHANGELOG.md` и `VERSION` в том же PR
  (или явно поясните в описании, почему версия не поднимается).
- Не коммитьте `.env`, ключи, токены, пароли, дампы БД, `_scratch/`, `bug_reports/`
  и `diagnostics/`. Секреты — только в локальном `.env` / ключнице.
- Сообщения коммитов — в стиле `fix(scope): ...`, `feat(scope): ...`,
  `docs: ...`, `test(scope): ...`.

## Безопасность

Не публикуйте уязвимости и секреты в обычных issue. Для сообщения об уязвимости
используйте приватный GitHub Security Advisory репозитория или напишите на
`help@synchroai.ru` с описанием шагов воспроизведения.

## Лицензия

Отправляя pull request, вы соглашаетесь, что ваш вклад распространяется на
условиях лицензии [MIT](LICENSE).
