# Synchro — личное AI-облако

Свой сервис для работы с ИИ: единый хаб чатов с любыми OpenAI-совместимыми моделями
(AITunnel, OpenRouter, Ollama, а также прямые API Gemini/Anthropic), проекты с пресетами
и ролями, работа с документами, голос, веб-поиск и удалённое исполнение задач на вашем
домашнем ПК. История и файлы хранятся на своём сервере, данные обезличиваются перед
отправкой во внешние ИИ.

**Принцип:** сервер — оркестрация и хранение; тяжёлые операции (сборка, офисный софт,
OCR) выполняются на агентах ваших устройств.

> **Статус: 2.7.35 — активная разработка, открытый исходный код (MIT).** Реализованы
> чаты со стримингом, память, поиск, проекты/пресеты/роли, файлы, голос, веб-поиск,
> ветвление, экспорт, настольный агент на Rust и мобильный PWA. Для работы моделей
> нужны base URL и ключ любого совместимого провайдера (OpenAI-compatible, Gemini
> или Anthropic).

Коротко и по-человечески, с картинками: **[`docs/00-overview/product-overview.md`](docs/00-overview/product-overview.md)**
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
- **Провайдеры:** OpenAI-compatible (AITunnel, OpenRouter, Ollama и др.) и прямые
  Gemini/Anthropic; без настроенного провайдера чат подскажет, что его нужно настроить.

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
шифрования ключей в профилях (не короче 32 символов). Сгенерировать:
`python -c "import secrets; print(secrets.token_urlsafe(48))"`. Мастер-ключ храните в
резервной копии отдельно от дампа БД: при его потере сохранённые ключи придётся ввести
заново.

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
- Подробно: [`docs/07-operations/operations.md`](docs/07-operations/operations.md).
- Обновление: `.\scripts\deploy.ps1 -Server root@YOUR_SERVER_IP` (или переменная
  окружения `SYNCHRO_SERVER`).

## Участие в разработке

Проект открыт для контрибьюторов: баг-репорты, идеи и pull request'ы приветствуются.
Правила, локальная настройка и команды проверок — в
[`CONTRIBUTING.md`](CONTRIBUTING.md). Лицензия — [MIT](LICENSE).

## Документация

С чего начать и что за что отвечает — на схеме:

![Карта документации: что читать и за что отвечает файл](docs/assets/documentation-map.svg)

**Вся карта раздела — [`docs/README.md`](docs/README.md).** Основное:

Для владельца и бизнеса:
- [`docs/00-overview/product-overview.md`](docs/00-overview/product-overview.md) — витрина простыми словами.
- [`docs/00-overview/charter.md`](docs/00-overview/charter.md) — устав: цели, не-цели, принципы, риски.
- [`docs/03-architecture/architecture.md`](docs/03-architecture/architecture.md) — архитектура, компоненты, ADR, схемы.
- [`docs/05-roadmap/roadmap.md`](docs/05-roadmap/roadmap.md) — план фаз и шагов.
- [`docs/01-business/business-model.md`](docs/01-business/business-model.md) — сегменты, тарифы, риски.
- [`docs/02-marketing/go-to-market.md`](docs/02-marketing/go-to-market.md) — конкуренты и позиционирование.
- [`docs/05-roadmap/ideas.md`](docs/05-roadmap/ideas.md) — бэклог идей и порядок работ.

Для разработки:
- [`docs/03-architecture/api-contract.md`](docs/03-architecture/api-contract.md) — контракт API.
- [`docs/07-operations/operations.md`](docs/07-operations/operations.md) — запуск, доступ, бэкапы.
- [`docs/06-contracts/`](docs/design) — контракты шагов (проекты, скилы, файлы, агент и др.).
- [`docs/03-architecture/design-system.md`](docs/03-architecture/design-system.md) — темы и доступность.
- [`docs/07-operations/performance.md`](docs/07-operations/performance.md) — узкие места и ускорение.

Для ИИ-агентов (процесс):
- [`docs/09-process/workflow.md`](docs/09-process/workflow.md) — роли, ворота G0–G7.
- [`docs/09-process/standards.md`](docs/09-process/standards.md) — стандарты кода и безопасности.
- [`docs/09-process/versioning.md`](docs/09-process/versioning.md) — версии и проверки.

История: [`docs/archive/`](docs/archive).

## План

Проект развивается этапами; подробности и статусы — в [`docs/05-roadmap/roadmap.md`](docs/05-roadmap/roadmap.md).
Номер вида «1.1», «1.2» — это **под-шаг внутри этапа** (целое — этап, с точкой — под-шаг).

1. **Этап 1** — фундамент + единый хаб чатов. ✅
   - 1.1 — вход через OAuth (Яндекс ID ✅; VK ID, Mail.ru, Google — по ключам).
   - 1.2 — прямые API (Gemini, Anthropic). ✅
   - 1.3 — язык интерфейса RU/EN. ✅
2. **Этап 2** — проекты, пресеты, роли, скилы, файлы, ветвление, экспорт. ✅
   - 2.9.1 — импорт чатов из внешних ИИ (черновик). ⬜
3. **Этап 3** — настольный агент на Rust (WS-задачи, MCP, голос). 🟡 в работе
   - 3.1 — роли клиентов и локальные возможности (черновик). ⬜
4. **Этап 3.5** — документы и обезличивание: RAG со ссылками на страницы, правка
   документов. ⬜
5. **Этап 4** — ключница и статистика: секреты для сторонних сервисов, учёт расхода. ⬜
6. **Этап 4.5** — личный секретарь: почта, календарь, заметки. ⬜
   - 4.5.1 — журнал дел и задач (черновик). ⬜
7. **Этап 5** — управление программами на ПК (SolidWorks/Photoshop и т.п.). ⬜
8. **Этап 6** — нативные приложения Android/iOS (PWA уже работает). ⬜

Подробно по каждому — в [`docs/05-roadmap/roadmap.md`](docs/05-roadmap/roadmap.md). Идеи и порядок работ —
в [`docs/05-roadmap/ideas.md`](docs/05-roadmap/ideas.md).

## Статус

Текущее состояние (статусы этапов — в разделе «План» и в
[`docs/05-roadmap/roadmap.md`](docs/05-roadmap/roadmap.md)):

| Что | Состояние |
|---|---|
| Развёртывание | VDS, Docker Compose; smoke-тест и UI проверены |
| Проверки | backend `pytest`/`ruff` и frontend `typecheck`/`build` — зелёные |
| Провайдер моделей | сейчас демо `mock`; реальный — настройкой base URL и ключа |
| Документация | структурирована, карта — [`docs/README.md`](docs/README.md) |

Актуальная версия — [`VERSION`](VERSION). Журнал изменений — [`CHANGELOG.md`](CHANGELOG.md).
