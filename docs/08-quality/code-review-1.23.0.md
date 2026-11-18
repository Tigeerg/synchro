# Ревью кода 1.23.0 и план исправления

> Статус: действующий · обновлено 2026-11-16.
> Аудитория: агент, владелец, безопасность.
> Покрывает: результаты независимого ревью нового функционала (0.144.1 → 1.23.0) и план
> исправления по приоритетам. НЕ покрывает: полный аудит старого кода и настольного клиента.
> Источники: `backend/app`, `frontend/src`, `sandbox`, `docker-compose.yml`.
> Владелец: verifier. Обновлено: 2026-11-16.
>
> **Обновление 2026-11-18:** замечания P0–P2 исправлены и выпущены в `1.27.0`–`1.37.0`
> (блокеры Б1–Б3 закрыты; Б2 — изоляция песочницы по UID). CI (pytest/ruff/typecheck/vitest/
> build/docs) зелёный.

## 1. Резюме

Проведено независимое ревью 73 коммитов (~17 тыс. строк) между 0.144.1 и 1.23.0:
секретарь (новости/календарь/задачи/дайджест), отчёты о проблемах, цепочки ролей, mid-turn
ветки, кодовый режим (apply_diff/чекпоинты/git/сборка), чекпоинты файлов, git-зеркало проекта,
vision, rate limits, полнотекстовый поиск.

**Вердикт: `returned`** — 3 блокера, ~15 средних, ~30 мелочей. Бэкенд-набор сам по себе
зелёный (1354 passed, ruff чист), но это не отменяет блокеров.

## 2. Как проверяли

| Проверка | Код возврата | Итог |
|---|---|---|
| `pytest -q` (весь бэкенд) | 0 | 1354 passed, 3 skipped |
| `ruff check` / `ruff format --check` | 0 | чисто |
| `alembic upgrade head` (SQLite) | 0 | до `0067` |
| `vitest run src/i18n/translation-keys.test.ts` | **1** | красный — блокер Б1 |
| Чтение кода, `grep`, точечные прогоны | — | подтверждение находок |

Оговорки: миграция `0066` (PG FTS) на PostgreSQL не прогонялась — **UNVERIFIED**.
Блокеры Б2/Б3 и часть средних подтверждены статически, не нагрузочно. На момент ревью
рабочее дерево было грязным (параллельный шаг 4.5.2), номера строк могут сместиться.

## 3. Блокеры (P0)

| # | Что | Где | Критерий приёмки |
|---|---|---|---|
| Б1 | Фронтенд-тесты красные: мёртвый `PresetSection.tsx` использует несуществующий ключ `sidebar.presetCatalog` (есть `sidebar.presetsCatalog`) | `frontend/src/components/layout/PresetSection.tsx:101-102`; ключ — `frontend/src/i18n/locales/ru.ts:137` | Удалить мёртвый `PresetSection.tsx` и `lib/presetSidebar.ts` (+ их тест); `vitest run` зелёный (0) |
| Б2 | Песочница одна на всех: `run_python` видит общий `/tmp/ws`, код одного чата читает файлы других чатов/аккаунтов | `sandbox/server.py:44,317-346`; `docker-compose.yml:121-122`; `backend/app/services/code_sandbox.py` | Код чата A не видит `/tmp/ws` чужого чата: изоляция воркспейсов (mount namespace/chroot/отдельный tmpfs на пользователя); тест |
| Б3 | Синхронный `subprocess.run` (git) и файловый I/O в `async def` стопорят единственный воркер uvicorn (до 60 с) | `backend/app/services/project_git.py:62-108,123-155`; роуты `api/routes/projects.py:126,157,229` | `run_git`/`materialize`/`_clear_worktree` вынести в `anyio.to_thread`; во время git-операции API отвечает (проверка параллельным запросом) |

## 4. Средние (P1)

### 4.1. Безопасность

| Что | Где | Направление |
|---|---|---|
| SSRF: не блокируется CGNAT `100.64.0.0/10` (нет `is_global`) | `services/url_fetch.py:25-37`, `services/news.py:42-54`, `services/ai/images.py:222-234` | заменить чёрный список на `not addr.is_global`; единая общая функция |
| SSRF: DNS-rebinding (TOCTOU) — проверка и connect резолвят отдельно | `services/url_fetch.py:55-78`, `news.py:71-78`, `images.py:253-260` | подключаться по проверенному IP (pin + `Host`) |
| `apply_diff` помечен `danger: safe` — правка без подтверждения вопреки контракту 3.4 | `skills/catalog.yaml:1531` | `danger: confirm` (или зафиксировать изменение в контракте) |
| `confirm` ставит сама модель (аргумент tool-call), не пользователь | `services/chat.py:1600-1602` | для критичных скиллов — подтверждение через UI/эндпоинт |
| Windows: путь `C:/…` пробивает зеркало git и пишет за пределы репозитория | `services/project_git.py:144-155`; источник `services/workspace.py:58-77` | в `normalize_path` запретить `:` и `Path(part).is_absolute()`/`drive`; в `materialize` отвергать абсолютный путь |
| Песочница достигает `http://backend:8000` по внутренней сети | `docker-compose.yml:62-64,130-131` | изолировать сеть раннера; уточнить докстроку |
| `assistant`: `project_id`/`conversation_id` не проверяются на владение | `services/assistant.py:138-139,278` | прогонять через `get_owned_project`/`get_owned_conversation` |

### 4.2. Корректность и отзывчивость

| Что | Где | Направление |
|---|---|---|
| `bug_reports`: синхронный файловый I/O и сборка ZIP в хендлере | `services/bug_reports.py:148-174,209-211,392,435-456`; роут `api/routes/bug_reports.py:94-95` | `run_in_threadpool` для write/rmtree/zip |
| `bug_reports`: файл читается в память до проверки размера | `api/routes/bug_reports.py:77` | потоковое чтение с лимитом или проверка `Content-Length` |
| `bug_reports`: гонка `public_id` (count+1) → дубликат → 500 | `services/bug_reports.py:136-145`; индекс `0061` | sequence/`FOR UPDATE` либо перехват `IntegrityError` с повтором |
| `news._store_entries`: `rollback()` рушит всю пачку и апдейт `last_fetched_at` | `services/news.py:277-311` | `begin_nested()` (SAVEPOINT) на запись или `ON CONFLICT DO NOTHING` |
| `news`: фильтр по теме в Python после `limit/offset`; `total` без темы | `services/news.py:348-376,403-431` | фильтровать темы в SQL; `total` с тем же фильтром |
| Классификатор mid-turn: вызов LLM не начисляется в расход | `services/classifier.py:65-95`; `api/routes/conversations.py:313-342` | аккумулировать токены/стоимость |
| Нет негативного кэша каталогов models.dev/AITunnel → до 5 с на запрос при недоступности | `services/models_catalog.py:83-97`; `services/provider_models.py:372-492` | короткий TTL на отрицательный результат; объединить кэши |
| `assistant`: нет пагинации; фильтр тега в Python | `services/assistant.py:375-386`; роут `api/routes/assistant.py:254-262` | `limit/offset`, фильтр в SQL |
| `assistant`: «сегодня» считается по UTC | `services/assistant.py:39-48,441-476` | таймзона пользователя |
| `file_versions`: синхронное копирование в `async` | `services/file_versions.py:69,109,154`; вызов `skills/handlers.py:879` | `run_in_threadpool` |
| `role_chain`: расход не начисляется при обрыве клиента | `services/role_chain.py:257-276` | начислять/коммитить в `finally` |
| `chat`: явный `model="auto"` может дать 409 | `services/chat.py:392-406` | прогонять выбранную роутингом модель через fallback-кандидатов |

### 4.3. Песочница и инфраструктура

| Что | Где | Направление |
|---|---|---|
| Роут `/cleanup` не реализован → воркспейсы в проде не чистятся (404 гасится) | `sandbox/server.py` (нет `/cleanup`); `services/code_sandbox.py:387` | добавить `/cleanup` в раннер (или использовать `/reset`) |
| Снапшоты до 80 МБ при tmpfs 64 МБ → падение всех чатов | `sandbox/server.py:48`; `docker-compose.yml:121-122` | лимит суммарного размера снапшотов / хранить вне tmpfs |
| Дефолт `SYNCHRO_AI_PROVIDER:-mock` в compose противоречит «remove mock» | `docker-compose.yml:32` | убрать дефолт `mock` |

### 4.4. Фронтенд

| Что | Где | Направление |
|---|---|---|
| Стрим/запросы без `AbortController`/cleanup → stale setState, гонки | `components/assistant/NewsPanel.tsx:42-122`; `pages/AssistantPage.tsx:70-136`; `components/assistant/AssistantChat.tsx:123-152`; `pages/ChatPage.tsx:712-737`; `components/admin/AdminBugReportsView.tsx:32-49` | abort на unmount, флаг `alive`, очистка таймеров |
| Дубль стрима чата поверх `streamChatMessage` | `components/assistant/AssistantChat.tsx:98-153` | переиспользовать `hooks/useChatStream` |
| `Intl.DateTimeFormat` в цикле 42 ячеек | `components/assistant/MonthCalendar.tsx:69,151-155` | создать форматтер один раз (`useMemo`) |
| Ручка перетаскивания недоступна клавиатурой | `components/assistant/TaskListEditor.tsx:156-163` | клавиатурное переупорядочивание или убрать `aria-label` |
| `RoleChainDialog`: `delta` переводит шаг в `done` раньше времени | `components/chat/RoleChainDialog.tsx:90-97` | отдельный статус «стримится» |
| `BugReportDialog`: обращение создаётся до загрузки вложений → дубликат при сбое | `components/bugReports/BugReportDialog.tsx:182-191` | сначала вложения, потом создание, либо идемпотентность |

## 5. Мелочи (P2)

- Мёртвый код: `lib/presetSidebar.ts`, `AssistantDialogEntity`, `bugReportsApi.list/remove`,
  `goals.update`/`events.update`/`events.remove`/`notes.update`, `ChainEvent`; ветка
  `provider === 'mock'` в `SettingsPage.tsx:259-260`.
- Бэкенд: дубль `_VISION_ID_HINTS` (`chat.py:75` и `provider_models.py:265`); мёртвая ветка
  `category == "selectable"` (`provider_models.py:293`); `ModelLimits.output` не используется;
  `role_chain` без тир-гейтинга; пустой текст роли обнуляет контекст; `promises` — ложные
  срабатывания и UTC; `_offload_tool_content` не чистит файлы; индексы по низкокардинальным
  полям (`ix_conversations_hidden`, `ix_bug_reports_status`); `workspace_file_versions.file_id`
  без FK; `run_workspace_command` пускает `pytest` с произвольными аргументами;
  `messages.content_tsv` объявлена в БД, но не в модели (риск autogenerate-drift).
- Мусор: `scripts/survey/build_google_form_short.gs`, `scripts/survey/gsplit/*` вне `_scratch/`;
  хардкод id Google-формы (`scripts/survey/build_google_form.gs:452`).
- Фронтенд: дубли форматтеров дат; `renderItem`/`renderTaskRow` без мемоизации.

## 6. Проверено и чисто

XSS в новом коде; owner-scoping всех новых роутов; шифрование и невыдача git-токена (env, не
argv); `charts.py`/`fetch_url`/`project_git` — без shell, с экранированием; FTS — bind-параметры;
миграции `0057–0067` обратимы и согласованы с моделями; лимиты tool loop и цепочки ролей; rate
limit на `/text`/`/download`; загрузка отчётов (Pillow-пересохранение, whitelist MIME, UUID-имена);
`defusedxml` для фидов; vision-путь.

## 7. План исправления

Порядок: P0 → P1 (безопасность) → P1 (корректность/инфра) → P1 (фронтенд) → P2.

| Шаг | Что | Роль | Файлы | Проверка |
|---|---|---|---|---|
| 1 (P0) | Удалить мёртвый `PresetSection.tsx` + `presetSidebar.ts` + тест | product-ux | `frontend/src/components/layout/`, `frontend/src/lib/` | `vitest run` → 0 |
| 2 (P0) | Изоляция воркспейсов песочницы между пользователями | builder + security | `sandbox/server.py`, `docker-compose.yml`, `services/code_sandbox.py` | тест: код чата A не видит чужой воркспейс |
| 3 (P0) | Вынести git-операции в `to_thread` | builder | `services/project_git.py`, `api/routes/projects.py` | API отвечает во время git-операции |
| 4 (P1) | SSRF: `is_global` + pin IP (единая функция) | builder | `services/url_fetch.py`, `news.py`, `ai/images.py` | тест на CGNAT и rebinding |
| 5 (P1) | `apply_diff` → `confirm`; `confirm` через UI для критичных скиллов | builder + product-ux | `skills/catalog.yaml`, `services/chat.py` | скилл требует подтверждения |
| 6 (P1) | `bug_reports`: threadpool, стриминг, `public_id`, маскирование `context` | builder | `services/bug_reports.py`, `api/routes/bug_reports.py` | тесты на лимит/гонку/маскирование |
| 7 (P1) | `news`: SAVEPOINT/`ON CONFLICT`, фильтр темы в SQL, `total` | builder | `services/news.py` | тесты на дедуп и тему |
| 8 (P1) | `/cleanup` в раннере; лимит снапшотов; убрать `mock` из compose | builder | `sandbox/server.py`, `docker-compose.yml` | тест cleanup |
| 9 (P1) | `assistant`: владение ссылками, пагинация, таймзона | builder | `services/assistant.py`, `api/routes/assistant.py` | owner-тесты |
| 10 (P1) | Расход: классификатор, цепочка при обрыве; негативный кэш каталогов | builder | `services/classifier.py`, `role_chain.py`, `models_catalog.py`, `provider_models.py` | тесты учёта/кэша |
| 11 (P1) | Фронтенд: abort/cleanup, `useChatStream` в AssistantChat, `useMemo` | product-ux | `components/assistant/*`, `pages/*`, `components/chat/*` | typecheck + тесты |
| 12 (P2) | Мёртвый код, дубли, мусор | builder + product-ux | см. раздел 5 | ruff/typecheck/тесты |

Крупные шаги — по протоколу: карточка PM → записка Архитектора → TDD → полные проверки
(`docs/09-process/versioning.md` §5) → Ревьюер → Безопасность (шаги 2, 4–6) → приёмка.

## 8. DoD и версия

- Гейты: `pytest -q`, `ruff check`, `ruff format --check`, `alembic upgrade head`; фронтенд —
  `npm run typecheck`, `vitest run`, `npm run build`; документация — `check_links.py`,
  `check_manifest.py`.
- Блокеры Б1–Б3 закрыть до беты; после — версия и `CHANGELOG.md` в том же коммите.
- Этот документ — docs-only, версию не поднимает (правки кода поднимут её отдельно).
