# Документация Synchro — карта

> Быстрый вход в `docs/`. 11 канонических веток: у каждой темы один дом, детали — внутри
> ветки. Всё на русском; код, комментарии и коммиты — на английском.

![Карта документации](assets/docs.map.svg)

<sub>*Карта: 11 веток и архив. Исходник — `assets/docs.map.svg`.*</sub>

## Ветки

| # | Ветка | О чём | Детали |
|---|---|---|---|
| 00 | [Общее описание](00-overview/README.md) | что это, для кого, боли, отличия | `product-overview.md`, `charter.md` |
| 01 | [Бизнес-стратегия](01-business/README.md) | сегменты, тарифный пул, экономика | `business-model.md`, `packages.md` |
| 02 | [Маркетинг и рынок](02-marketing/README.md) | конкуренты, позиционирование, упаковка | `go-to-market.md` |
| 03 | [Архитектура](03-architecture/README.md) | компоненты, данные, потоки, ADR | `architecture.md`, `api-contract.md` |
| 04 | [Агенты и скиллы](04-agents/README.md) | пресеты, роли, скиллы, tool loop | `04-agents/presets-and-team.md`, `04-agents/skills-internals.md` |
| 05 | [План выполнения](05-roadmap/README.md) | этапы, приоритеты, бэклог | `roadmap.md`, `ideas.md` |
| 06 | [Контракты шагов](06-contracts/README.md) | контракты реализации и их статусы | `06-contracts/step-*.md` |
| 07 | [Эксплуатация](07-operations/README.md) | деплой, бэкапы, диагностика, инциденты | `07-operations/operations.md` |
| 08 | [Качество и право](08-quality/README.md) | тесты, безопасность, 152-ФЗ, лицензии | `09-process/standards.md` |
| 09 | [Процесс](09-process/README.md) | роли, цикл задачи, ворота, стиль docs | `09-process/workflow.md`, `09-process/docs-style.md` |
| 10 | [Версии и баги](10-changelog/README.md) | релиз-ноты и журнал багов | `CHANGELOG.md`, `10-changelog/bugs.md` |
| 11 | [Глоссарий](11-glossary/README.md) | термины — единственный дом | — |

Архив (реализованные контракты и старые планы) — `archive/`.

## С чего начать

- **Владелец / новый человек** → [00 · Общее описание](00-overview/README.md), затем
  [05 · План](05-roadmap/README.md).
- **Агент** → `AGENTS.md`, [09 · Процесс](09-process/README.md), `MANIFEST.yaml`.
- **Разработчик** → [03 · Архитектура](03-architecture/README.md), [04 · Агенты](04-agents/README.md).
- **Бизнес** → [01 · Бизнес](01-business/README.md), [02 · Маркетинг](02-marketing/README.md).

## PDF (`pdf/`)

- **Ветки:** `pdf/00-overview.pdf` … `pdf/11-glossary.pdf` (каждая — со схемами).
- **Крупные документы:** `product-overview`, `business-model`, `roadmap`, `go-to-market`,
  `charter`, `workflow`, `roles`, `operations`, `design-system`, `packages`,
  `presets-and-team`.
- Сборка: `python scripts/docs/build_pdf.py <док> <out>`

## Ревизия и порядок

- [`09-process/docs-revision-plan.md`](09-process/docs-revision-plan.md) — план ревизии и карта миграции.
- [`MANIFEST.yaml`](MANIFEST.yaml) — машинная карта: владельцы, источники, маршруты «код → документы».
- [`09-process/docs-style.md`](09-process/docs-style.md) — единый стиль и DoD.

Проверки: `python scripts/docs/check_links.py`, `check_manifest.py`, `build_pdf.py`.

## Правила

- Один источник правды на тему: канон в одной ветке, остальные ссылаются.
- Изменения — вместе с `CHANGELOG.md`/`VERSION` (или явной пометкой, почему версия не поднимается).
- Ссылки проверяемы; схемы — пастельный SVG (скилл `drawio`), стрелки не наезжают на блоки.
