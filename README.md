# Synchro — личное AI-облако

Свой сервис для работы с ИИ: единый хаб чатов с любыми OpenAI-совместимыми моделями
(AITunnel, OpenRouter, Ollama, а также прямые API Gemini/Anthropic), проекты с пресетами
и ролями, работа с документами, голос, веб-поиск и удалённое исполнение задач на вашем
домашнем ПК. История и файлы хранятся на своём сервере, данные обезличиваются перед
отправкой во внешние ИИ.

**Принцип:** сервер — оркестрация и хранение; тяжёлые операции (сборка, офисный софт,
OCR) выполняются на агентах ваших устройств.

> **Статус: 0.65.9 — рабочий продукт, развёрнут на VDS.** Реализованы чаты со стримингом,
> память, поиск, проекты/пресеты/роли, файлы, голос, веб-поиск, ветвление, экспорт,
> настольный агент на Rust и мобильный PWA. Сейчас включён демо-провайдер `mock`; для
> реальных моделей нужны base URL и ключ любого совместимого провайдера.

Коротко и по-человечески, с картинками: **[`docs/product-overview.md`](docs/product-overview.md)**
(и печатная версия — [`docs/pdf/product-overview.pdf`](docs/pdf/product-overview.pdf)).

## Что уже работает

- **Единый хаб чатов:** общая история, потоковый ответ, смена модели на ходу, поиск,
  теги, закрепление, архив, ветвление диалога.
- **Мультипровайдерность:** профили API с зашифрованными ключами; OpenAI-compatible и
  прямые адаптеры Gemini/Anthropic. Смена провайдера — настройка, а не переезд.
- **Проекты, пресеты и роли:** 12 пресетов, 16 ролей, модель под роль; правила проекта.
- **Файлы и документы:** загрузка и просмотр, многие форматы (DOCX/PDF/XLSX/PPTX и др.),
  извлечение текста, конспект больших файлов, маскирование персональных данных.
- **Голос:** озвучка ответов (серверный TTS) и распознавание речи (включая серверный STT).
- **Веб-поиск** ассистента (`web_search`) во всех чатах.
- **«Флоу»:** быстрый свободный диалог с короткой памятью и переносом в проект.
- **Экспорт/импорт** всех данных одним архивом.
- **Настольный агент (Rust):** задачи на вашем ПК по WebSocket, allowlist, таймаут,
  «стоп-кран»; MCP-инструменты; локальный голос.
- **Вход владельца:** argon2, JWT access/refresh, отзыв сессий, ключи устройств (в БД —
  только хэш); вход через Яндекс ID.
- **Учёт расхода:** токены и стоимость в рублях по ценам из конфигурации.
- **PWA и язык:** установка на телефон, тёмная/светлая тема, RU/EN с синхронизацией.
- **Демо-режим:** без ключа провайдера работает `mock`.

## Структура

```
backend/    FastAPI-оркестратор, async SQLAlchemy, Alembic, тесты
frontend/   React + Vite + TypeScript + Tailwind, PWA
desktop/    Настольный агент и клиент — Этап 3 (Rust: agent, mcp, ui)
docs/       документация (карта — docs/README.md)
scripts/    деплой, smoke-тест, резервное копирование
```

## Быстрый старт (локально)

Бэкенд:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Фронтенд (в отдельном окне):

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Открыть `http://localhost:5173`. Первый зарегистрированный аккаунт — владелец.
Документация API: `http://127.0.0.1:8000/api/docs`.

Для нескольких API-провайдеров задайте `SYNCHRO_SECRETS_KEY` в `.env` — мастер-ключ для
шифрования ключей в профилях. Сгенерировать:
`python -c "import secrets; print(secrets.token_urlsafe(48))"`. Без него работают только
`mock`-профили. Мастер-ключ храните в резервной копии отдельно от дампа БД: при его потере
сохранённые ключи придётся ввести заново.

Проверки:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .

cd ..\frontend
npm.cmd run typecheck
npm.cmd run build
```

## Сервер

- Ubuntu 24.04, Docker Compose, PostgreSQL+pgvector, nginx-фронтенд.
- Наружу открыт только SSH; веб слушает `127.0.0.1:8080` и доступен через SSH-туннель
  или исходящий туннель.
- Подробно: [`docs/ops/operations.md`](docs/ops/operations.md).
- Обновление: `.\scripts\deploy.ps1`.

## Документация

**Вся карта раздела — [`docs/README.md`](docs/README.md).** Основное:

Для владельца и бизнеса:
- [`docs/product-overview.md`](docs/product-overview.md) — витрина простыми словами.
- [`docs/charter.md`](docs/charter.md) — устав: цели, не-цели, принципы, риски.
- [`docs/architecture.md`](docs/architecture.md) — архитектура, компоненты, ADR, схемы.
- [`docs/roadmap.md`](docs/roadmap.md) — план фаз и шагов.
- [`docs/business-model.md`](docs/business-model.md) — сегменты, тарифы, риски.
- [`docs/competitive-analysis.md`](docs/competitive-analysis.md) — конкуренты.
- [`docs/ideas.md`](docs/ideas.md) — бэклог идей и порядок работ.

Для разработки:
- [`docs/api-contract.md`](docs/api-contract.md) — контракт API.
- [`docs/ops/operations.md`](docs/ops/operations.md) — запуск, доступ, бэкапы.
- [`docs/design/`](docs/design/) — контракты шагов (проекты, скилы, файлы, агент и др.).
- [`docs/ops/design-system.md`](docs/ops/design-system.md) — темы и доступность.
- [`docs/ops/performance.md`](docs/ops/performance.md) — узкие места и ускорение.

Для ИИ-агентов (процесс):
- [`docs/process/workflow.md`](docs/process/workflow.md) — роли, ворота G0–G7.
- [`docs/process/standards.md`](docs/process/standards.md) — стандарты кода и безопасности.
- [`docs/process/versioning.md`](docs/process/versioning.md) — версии и проверки.

История: [`docs/archive/`](docs/archive/).

## План

Проект развивается этапами; подробности и статусы — в [`docs/roadmap.md`](docs/roadmap.md).

1. **Этап 1.5** — фундамент + единый хаб чатов. ✅
2. **Этап 1.6** — OAuth-вход (Яндекс ID ✅; VK ID, Mail.ru, Google — по ключам).
3. **Этап 1.7** — прямые API (Gemini, Anthropic). ✅
4. **Этап 1.8** — язык интерфейса RU/EN. ✅
5. **Этап 2** — проекты, пресеты, роли, скилы, файлы, ветвление, экспорт. ✅
6. **Этап 3** — настольный агент на Rust (WS-задачи, MCP, голос). 🟡 в работе
7. **Дальше** — личный секретарь (этап 4.5), внешние источники файлов, биллинг и
   мультиклиентность, нативные приложения (этап 6). См. [`docs/ideas.md`](docs/ideas.md).

## Статус

| Что | Состояние |
|---|---|
| Проектная документация | готова, структурирована (`docs/README.md`) |
| Этап 1.5 — фундамент + хаб | реализован, проверки зелёные, развёрнут на VDS |
| Этап 1.6 — вход | Яндекс ID реализован; остальные ждут Client ID/Secret |
| Этапы 1.7–1.8 — прямые API, язык | реализованы; живые вызовы ждут ключ |
| Этап 2 — проекты, скилы, файлы, ветвление, экспорт | реализован |
| Этап 3 — настольный агент | реализован в значительной части (WS-задачи, MCP, голос) |
| Реальный провайдер моделей | ждёт base URL и ключ; сейчас демо `mock` |
| Мультиклиентность, биллинг, секретарь | в планах ([`docs/ideas.md`](docs/ideas.md)) |

Актуальная версия — [`VERSION`](VERSION). Журнал изменений — [`CHANGELOG.md`](CHANGELOG.md).
