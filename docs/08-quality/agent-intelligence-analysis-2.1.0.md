# Агентное мышление 2.1.0: анализ выбора инструментов и влияния скиллов

> Статус: техническая записка · 2026-12-23. Аудитория: владелец, разработчики.
> Покрывает: как модель получает инструменты, tier/gating, user-skills overlays и allowlist, permission policy, режимы (plan/research), subagent и что можно считать «умностью агента».
> Не покрывает: поведение внешнего провайдера моделей на уровне provider API, полную приёмку релиза.
> Источники: Git `9efcfa7` (ветка `project-workspace-ux`), анализ кода. Владелец: verifier.
> Обновлено: 2026-12-23.

## Вывод

Модель **получает список инструментов**, который формирует сервис (`_resolve_skills`), фильтрует по edition (tier) и передаёт провайдеру (`_tool_specs`). **На выбор инструмента влияют:**

- Настройки edition (tier: base vs pro) через `filter_skills_by_tier`.
- Роль и её скиллы (`skills_for_agent`).
- Обязательный набор инструментов (управление чатом, файлы, проекты, `update_plan`, `run_subagent`, поиск/браузер при готовности).
- Allowlist от привязанных user-skills (`user_skill_allowlist`) — проверяется при выполнении, до permission policy.
- Политика разрешений (`evaluate_permission`) — может deny/ask.
- Подтверждение (`approval`) и allowlist-ограничение user-skills в `_execute_tool_call`.
- Режимы `plan_mode`/`research_mode` — через системные блоки и дополнительный `web_search`/`research` (если включено).
- Контекст: `_recent_tool_context`, `_plan_context`, платформенные подсказки, `user_skill_overlays`.

**Что можно считать «умностью агента»**: модель сама выбирает инструмент из списка, но список и границы задаёт сервер. Ключевая идея — серверная проверка (allowlist + policy) важнее «уговора» в промпте.

## 1. Схема выбора инструментов

| Этап | Код (`9efcfa7`) | Результат для модели |
|---|---|---|
| **1. Сбор скиллов** | `chat.py:2012–2054` `_resolve_skills` | `role_skills` + `always` (управление чатом, файлы, документы, проекты, `update_plan`, `run_subagent`) + `web_search`/`research` (если `web_search_ready`) + `browser_read` (если `browser_ready`) |
| **2. Фильтрация по tier** | `chat.py:2044` → `filter_skills_by_tier(resolved, settings.allowed_skill_tiers)` | `settings.allowed_skill_tiers` (`config.py:688–692`): `{"base","pro"}` для business, `{"base"}` для community/starter |
| **3. Уникализация** | `chat.py:2047–2053` | Один `ToolSpec` на `skill.key` (Stage 6.2) |
| **4. Спецификации** | `chat.py:2057–2065` `_tool_specs` | `ToolSpec(name=skill.key, description=skill.description, parameters=skill.input_schema)` |
| **5. Передача провайдеру** | `chat.py:833, 995` | `tools = _tool_specs(allowed_skills)` → `provider.stream(messages, model, tools)` |

**Пояснение.** Модель не видит, какие роли/пользовательские скиллы лежат в основе списка — видит только финальный набор `ToolSpec`. Системные блоки (`PLAN_STEPS_HINT`, `PLAN_MODE_HEADER`, `RESEARCH_*`, user-overlays) — это контекст, а не инструменты.

## 2. Ограничения и gating по tier

**Source:** `backend/app/core/config.py:688–692`.

```python
@property
def allowed_skill_tiers(self) -> frozenset[str]:
    """Skill tiers enabled by the edition. `business` = base + specialized."""
    if self.edition == "business":
        return frozenset({"base", "pro"})
    return frozenset({"base"})
```

**Эффект:** community/starter получают только `base`; business — `base` и `pro`. Фильтр применяется одинаково к ролям и к всегда-доступным скиллам (`chat.py:2044`).

**Состояние:** отдельного теста на фильтрацию по edition нет; она косвенно задействована в золотых тестах и тестах каталога.

## 3. User-skills: overlays, allowlist, device

### 3.1 System blocks (`_user_skill_overlays`)

**Source:** `chat.py:2068–2090`, `chat.py:2303–2337`.

Привязанные к агенту enabled user-skills добавляются как системные блоки:

```python
name = (skill.name or skill.key).strip()
blocks.append(f"[Пользовательский скилл: {name}]\n{body}")
```

Это влияет на поведение модели (стиль, приоритеты), но **не меняет** список инструментов. Блоки идут в `messages` наравне с планом, историей и платформенными подсказками.

### 3.2 Allowlist (`user_skill_allowlist`)

**Source:** `services/user_skills.py:270–283`, проверка — `chat.py:2543–2549`.

`user_skill_allowlist` собирает union всех `tool_allowlist` привязанных user-skills. Если allowlist непустой и `call.name` не входит в него, выполнение блокируется: `"инструмент <name> не входит в разрешённый список этого скила"`.

**Факт порядка в `9efcfa7`:** проверка allowlist идёт **до** подтверждения (`approval`) и **до** `evaluate_permission` (`chat.py:2543–2566`). Это согласуется с комментарием «a bound user skill's non-empty allowlist bounds this agent's tool set regardless of the prompt text».

### 3.3 Device execution

**Source:** `services/user_skills.py:286–314, 310–327`; `chat.py:2637–2670`.

Если user-skill помечен `executors=[device]` без `server`, а скилл — кодовый (`run_python`, `write_file`, `read_file`), вызов уходит на устройство через `skill.run`. Если онлайн-устройства нет — понятная ошибка, без серверного фолбэка. Это ключевая граница: platform-unsafe код пользователя не выполняется на сервере.

## 4. Permission policy и подтверждение

**Source:** `chat.py:2551–2603`.

Порядок в `_execute_tool_call` (по коду):

1. Allowlist user-skills (`2543–2549`).
2. Проверка соответствия `approval` (`2555–2562`) — подделка `confirm: true` в аргументах модели не считается согласием.
3. `evaluate_permission` (`2564–2570`) — `deny` блокирует, `ask` создаёт `PendingTool` для диалога.
4. `execution_arguments` получает `confirm: True` только если `approval` получен сервером или `policy.decision == "allow"` (`2598–2603`).

Модель не может самостоятельно выдать `confirm`.

## 5. Режимы и дополнительные инструменты

- **`plan_mode`:** системные блоки `PLAN_MODE_HEADER`/`PLAN_MODE_INSTRUCTION` и `update_plan` (инструмент теперь доступен в любом чате: `chat.py:2028`; `update_plan` — всегда в `always`, не только при plan_mode). В plan_mode разрешены только read-only скиллы (whitelist в `chat.py:143+`).
- **`research_mode`:** при `web_search_ready` добавляются `web_search` и `research`; подмешивается `RESEARCH_*` инструкция. Расход учитывается.
- **`run_subagent`:** новый инструмент (`9d7c93d`) — всегда в `always` (`chat.py:2028`). Запускает изолированную роль через `role_chain.run_role_chain(..., roles=[role], persist=False)`; по умолчанию роль `researcher`, недоступно в «Флоу», ограничение длины задачи 8000 символов, ответ обрезается до 8000 символов. В `_tool_loop` субагент не пишет сообщения в текущий чат.

## 6. Что можно считать «умностью агента»

- **Выбор инструмента** — модель решает сама, но из списка, который сформирован сервером.
- **Контекст решения** — потоковая история (`_recent_tool_context`), план (`_plan_context`), системные блоки, user-skill overlays.
- **Границы** — tier-фильтр, allowlist, policy, approval, device-only исполнители. Всё это защитные механизмы, а не «доверие к промпту».

## 7. Проверено локально (HEAD `9efcfa7`)

| Команда | Результат |
|---|---|
| `pytest -q tests/test_user_skills.py tests/test_routing.py tests/test_tool_loop.py -k "not alembic"` | 36 passed |
| `pytest -q tests/test_subagent_skill.py` (если есть в каталоге) | см. прогон ниже |
| `python scripts/docs/check_links.py` | 0 битых |
| `python scripts/docs/check_manifest.py` | 0 проблем |

Тестирование реальных моделей с разными allowlists/overlays не проводилось (нужен живой провайдер).

## 8. Рекомендации

| Приоритет | Наблюдение | Действие |
|---|---|---|
| **P2** | Нет отдельного теста на `edition` (base/pro) в `filter_skills_by_tier` | Добавить тест: business видит pro-скиллы, community/starter — нет; проверить, что `allowed_skill_tiers` применяется и к `always`, и к `role_skills`. |
| **P2** | Взаимодействие allowlist ↔ policy (deny/ask) мало покрыто тестами | Добавить тест: allowlist не содержит скилл → блок до policy; allowlist содержит, а policy deny → всё равно deny. |
| **P2** | `run_subagent` расширяет список всегда-доступных инструментов; он не в `CHAT_MANAGEMENT_SKILL_KEYS`, а добавляется отдельно | Зафиксировать это в документации/тесте; проверить, что allowlist user-skills корректно блокирует `run_subagent` при необходимости. |
| **P2** | `list_skills` возвращает полный каталог без filtration by current permissions | Уточнить, нужно ли показывать модели скиллы, которые она не сможет вызвать (для «умности» это может быть полезно, но и создаёт шум). |
| **P2** | `_user_skill_overlays` — прозрачный код | Добавить комментарий, что overlays не меняют список инструментов (уже есть в docstring; можно усилить). |

## 9. Вывод

Механизм выбора инструментов в 2.1.0 зрелый: список формируется централизованно, фильтруется по edition, ограничивается allowlist и policy, а пользовательские скиллы влияют и на контекст, и на границы выполнения. Умность агента — это выбор в пределах заданного списка плюс контекст; границы обеспечиваются серверной проверкой, а не текстом промпта. Основные улучшения — тесты на совместное действие ограничений и уточнение поведения `run_subagent`/`list_skills`.
