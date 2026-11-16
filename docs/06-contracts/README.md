# 06 · Контракты шагов

> Статус: индекс · обновлено 2026-11-16.
> Аудитория: агент, разработчик.
> Покрывает: контракты реализации, их статусы и где лежат.
> НЕ покрывает: актуальную архитектуру (03) — контракты описывают **шаг**, не текущее состояние.
> Детали: `step-*.md` в этой папке.

## 1. Что считаем контрактом

Контракт шага фиксирует **что именно** реализуется: цель, что входит/не входит, данные
(таблицы, миграции), API, тесты, критерии приёмки. После реализации актуальное поведение
живёт в архитектуре/API, а контракт становится историей.

**Статусы:** `заморожен` (менять только через распорядителя) · `черновик` · `реализовано`.

## 2. Статус контрактов

Таблица генерируется из шапок контрактов: `python scripts/docs/contracts_status.py`.
Не правьте её вручную — меняйте статус в самом контракте.

<!-- AUTO-GENERATED:contracts START -->
| Контракт | Статус |
|---|---|
| `admin-panel-design.md` | черновик |
| `package-business-documents-design.md` | черновик |
| `project-canvas-design.md` | черновик |
| `step-1.1-design.md` | заморожен |
| `step-2.1.1-design.md` | заморожен |
| `step-2.10-quotas-design.md` | заморожен |
| `step-2.10.1-invite-design.md` | черновик |
| `step-2.10.2-managed-keys-design.md` | черновик |
| `step-2.11-design.md` | заморожен |
| `step-2.12-design.md` | черновик |
| `step-2.12-e0-runbook.md` | — |
| `step-2.13-design.md` | черновик |
| `step-2.14-design.md` | заморожен |
| `step-2.2.1-doc-generate-design.md` | черновик |
| `step-2.2.2-image-generate-design.md` | заморожен |
| `step-2.2.3-research-mode-design.md` | заморожен |
| `step-2.3-user-presets-design.md` | черновик |
| `step-2.3.1-agent-customization-design.md` | черновик |
| `step-2.5-design.md` | заморожен |
| `step-2.5.2-design.md` | заморожен |
| `step-2.6.10-project-map-design.md` | заморожен |
| `step-2.6.11-model-preferences-design.md` | заморожен |
| `step-2.6.12-profile-category-models-design.md` | заморожен |
| `step-2.6.7-design.md` | заморожен |
| `step-2.6.8-context-window-design.md` | заморожен |
| `step-2.6.9-drawio-projects-design.md` | заморожен |
| `step-2.7-design.md` | заморожен |
| `step-2.7.2-design.md` | заморожен |
| `step-2.7.3-design.md` | заморожен |
| `step-2.7.4-large-context-design.md` | черновик |
| `step-2.7.5-image-proxy-design.md` | черновик |
| `step-2.8-design.md` | заморожен |
| `step-2.9-design.md` | заморожен |
| `step-2.9.1-design.md` | черновик |
| `step-3-design.md` | — |
| `step-3.1-mcp-tools-design.md` | черновик |
| `step-3.1-voice-design.md` | заморожен |
| `step-3.2-agent-mode-design.md` | черновик |
| `step-4.5.1-design.md` | черновик |
| `task-aitunnel-billing.md` | — |
<!-- AUTO-GENERATED:contracts END -->

> Реализованные контракты (`step-2`, `step-2.2`, `step-2.4`, `step-2.6`, `viewer-load-plan`)
> перенесены в [`../archive/contracts/`](../archive/contracts/).

## 3. Политика архива

- Активные и черновые контракты — в этой папке.
- Реализованные — помечаются «реализовано в X» и переносятся в `archive/contracts/`.
- Не дублировать актуальные правила в контрактах: правила — в архитектуре/стандартах.

## 4. Где детали

Эта папка — все контракты и дизайн-записки. Карта для агента — `docs/MANIFEST.yaml`
(группа `step-contracts`).
