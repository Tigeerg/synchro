# Документация Synchro — карта раздела

> Быстрый вход в `docs/`. Начните здесь, если не знаете, какой файл открыть.
> Всё на русском; код, комментарии и коммиты — на английском.

![Карта документации: что читать и за что отвечает файл](assets/documentation-map.svg)

## Ревизия и порядок (в работе)

Документация приводится к единой структуре и стилю:

- [`design/docs-revision-plan.md`](design/docs-revision-plan.md) — план ревизии, целевые ветки
  и карта миграции файлов;
- [`MANIFEST.yaml`](MANIFEST.yaml) — машинная карта: документы, владельцы, источники, маршруты
  «код → документы»;
- [`process/docs-style.md`](process/docs-style.md) — единый стиль и DoD документов.

Проверки: `python scripts/docs/check_links.py`, `check_manifest.py`, `build_pdf.py`.

## Если вы владелец или новый человек — начните отсюда

1. [`product-overview.md`](product-overview.md) — **витрина продукта простыми словами**:
   что это, возможности, конкуренты, кейсы, термины (+ блок-схемы). Лучшая точка входа.
2. [`charter.md`](charter.md) — устав: зачем проект, цели и не-цели, принципы, риски.
3. [`architecture.md`](architecture.md) — как всё устроено, компоненты, ADR (простым языком).
4. [`roadmap.md`](roadmap.md) — план: что сделано, что дальше, по фазам и шагам.

## Бизнес и продвижение

- [`business-model.md`](business-model.md) — сегменты, себестоимость, тарифы, мультиклиентность.
- [`go-to-market.md`](go-to-market.md) — конкуренты, позиционирование, преимущества для текстов и продаж.
- [`packages.md`](packages.md) — каталог пакетов готовых решений (товар слоя 2).
- [`ideas.md`](ideas.md) — бэклог идей: что хотим, статусы, порядок выполнения.

## Разработка и интеграции

- [`api-contract.md`](api-contract.md) — замороженный контракт API (источник правды для
  параллельной работы бэкенда и фронтенда).
- [`ops/operations.md`](ops/operations.md) — запуск, доступ, обновление, резервные копии.
- [`ops/performance.md`](ops/performance.md) — измерения, узкие места, план ускорения.
- [`ops/design-system.md`](ops/design-system.md) — темы, палитра, доступность (WCAG).

## Графика (`assets/`)

Векторные блок-схемы (SVG) к документам. Стиль — пастельный «house style» (см. скил
`.opencode/skills/drawio`). Рисуются вручную как SVG, встраиваются в markdown
через `![](assets/...)`.

- `assets/product-overview.*.svg` — схемы к [`product-overview.md`](product-overview.md):
  структура, архитектура, голосовой сценарий.
- `assets/architecture.*.svg` — схемы к [`architecture.md`](architecture.md): компоненты
  и связи, три сценария, технологический стек.
- `assets/charter.vision.svg` — схема к [`charter.md`](charter.md): видение, направления,
  принципы, границы.
- `assets/workflow.gates.svg` — схема к [`process/workflow.md`](process/workflow.md):
  цикл задачи и ворота G0–G7.
- `assets/roles.hierarchy.svg` — схема к [`process/roles.md`](process/roles.md): иерархия
  ролей.
- `assets/operations.topology.svg` — схема к [`ops/operations.md`](ops/operations.md):
  топология сервера и устройств.
- `assets/design-system.palette.svg` — схема к [`ops/design-system.md`](ops/design-system.md):
  палитра светлой темы и доступность.
- `assets/packages.structure.svg` — схема к [`packages.md`](packages.md): анатомия пакета.
- `assets/presets.*.svg` — схемы к [`design/presets-and-team.md`](design/presets-and-team.md):
  команда пресета, цикл вызова инструмента, путь пользователя, карта каталога.
- `assets/business.*.svg` — схемы к [`business-model.md`](business-model.md): экономика,
  лестница, матрица продуктов и hosted-модель (`business.hosted.*`: тарифы, структура цены,
  точка безубыточности).

## PDF (`pdf/`)

Готовые печатные версии документов (собранные из markdown со встроенными схемами).

- `pdf/product-overview.pdf` — витрина продукта [`product-overview.md`](product-overview.md).
- `pdf/business-model.pdf` — бизнес-модель [`business-model.md`](business-model.md).
- `pdf/roadmap.pdf` — план этапов [`roadmap.md`](roadmap.md).
- `pdf/go-to-market.pdf` — рынок, конкуренты и позиционирование [`go-to-market.md`](go-to-market.md).
- `pdf/charter.pdf` — устав проекта [`charter.md`](charter.md).
- `pdf/workflow.pdf` — протокол и ворота [`process/workflow.md`](process/workflow.md).
- `pdf/roles.pdf` — роли и словарь [`process/roles.md`](process/roles.md).
- `pdf/operations.pdf` — эксплуатация и топология [`ops/operations.md`](ops/operations.md).
- `pdf/design-system.pdf` — дизайн-система [`ops/design-system.md`](ops/design-system.md).
- `pdf/packages.pdf` — каталог пакетов [`packages.md`](packages.md).
- `pdf/presets-and-team.pdf` — пресеты и их команда [`design/presets-and-team.md`](design/presets-and-team.md).

## Контракты шагов (`design/`)

Замороженные и черновые контракты по каждому шагу плана — **что именно** реализуется
(схемы, эндпоинты, миграции). Полный список — в [`../AGENTS.md`](../AGENTS.md), раздел
«Проект». Статусы (заморожен/черновик) — в шапке каждого файла.

- [`design/presets-and-team.md`](design/presets-and-team.md) — **как работают пресеты,
  роли, скилы и вызов инструментов** простыми словами, с 4 схемами.
- [`design/step-3-design.md`](design/step-3-design.md) — рамки Шага 3: настольный агент
  и клиент на Rust, Tauri, MCP (разделы 9–15 — черновик 3.1).

## Процесс работы (`process/`)

Как работают люди и ИИ-агенты: роли, цикл задачи (TDD), ворота G0–G7, стандарты, версии.

- [`process/workflow.md`](process/workflow.md) — протокол, роли, ворота.
- [`process/roles.md`](process/roles.md) — шпаргалка по ролям и словарь.
- [`process/standards.md`](process/standards.md) — стандарты кода, данных, безопасности, git.
- [`process/versioning.md`](process/versioning.md) — версии и обязательные проверки.
- [`process/bugs.md`](process/bugs.md) — журнал багов.

## Анализ и история

- [`analysis/`](analysis/) — аналитические записки (переход Python→Rust, управление
  контекстом, [`dev-gateway.md`](analysis/dev-gateway.md) — шлюз для dev-команд).
- [`archive/`](archive/) — исходные планы и оценки (историческое, не актуальная правда).

## Правила ведения документации

- **Один источник правды на тему.** Если тема описана в двух местах — оставляем канон,
  а во втором даём ссылку (не копию).
- **Статус в шапке.** У контрактов — «заморожен/черновик»; у документов — дата и версия.
- **Изменения — вместе с кодом.** Правка кода и `CHANGELOG.md`/`VERSION` — в одном коммите.
- **Ссылки проверяемы.** Перед коммитом — что все ссылки на файлы живые.
