# Агентное ядро: сохраняемое исполнение и синхронизация

> Статус: черновик, обследование и контракт, на согласовании; слайсы Э1.1 и Э1.2
> реализованы за флагом `agent_journal_enabled` · 2026-12-03.
> Аудитория: владелец, архитектор, разработчики, ревьюер.
> Покрывает: обследование текущего исполнения агента, целевую модель данных и
> интерфейсов, границы поставок по этапам, владение файлами, включение и откат.
> НЕ покрывает: реализацию, дизайн UI, конкретные сроки. Не заморожено.
> База обследования: `19315e1` (задание ссылается на `7505df30`; с тех пор появились
> перенос проектов, Б1/Б1-UI и правки деплоя).
> Источники: код `backend/app`, `frontend/src`, `desktop/`, контракты
> `docs/06-contracts/`, процесс `docs/09-process/`.
> Владелец: lead. Обновлено: 2026-12-03.

## 1. Цель и не-цели

Цель — дать агентному исполнению те же базовые свойства, что у OpenCode: сохраняемая
история шагов, исполнение, не зависящее от браузера, синхронизация устройств, понятные
разрешения, единое рабочее пространство и настраиваемый контекст.

Не-цели: переписывание продукта, микросервисы, Celery, смена FastAPI/PostgreSQL/React/Rust,
публичный демонстрационный провайдер, автоматический повтор внешних действий с
неизвестным результатом, гарантия «ровно один раз» для внешних эффектов, копирование
кода OpenCode без проверки лицензии.

## 2. Границы и нумерация

В репозитории уже заняты буквы: в `agent-project-behavior-design.md` **А** — поведение с
проектами (реализовано), **Б** — матрица разрешений (Б1/Б1-UI сделаны, Б2/Б3 нет),
**В** — чистая лента (не начата). Чтобы не путать два набора, этапы задания нумеруются
как **Э1–Э7** (ядро); буквы задания указываются в скобках.

| Этап ядра | Буква задания | Задача |
|---|---|---|
| Э1 | А | Сохраняемая история исполнения |
| Э2 | Б | Исполнение независимо от браузера |
| Э3 | В | Синхронизация клиентов |
| Э4 | Г | Разрешения и продолжение после ожидания |
| Э5 | Д | Единое рабочее пространство |
| Э6 | Е | Контекст и настройки поведения |
| Э7 | Ж | Расширения и фоновая работа |

Существующие Б2/Б3 (матрица разрешений и проектные разрешения) **входят в Э4** и
отдельным треком больше не идут: у них одна модель данных и один резолвер политики.

Первый заход ограничен обследованием и этим контрактом. Производственное поведение не
меняется, пока контракт не согласован.

## 2.1. Таблица требований и статусов

Статусы: `запланировано` · `в работе` · `реализовано, не проверено` · `проверено
исполнителем` · `принято независимым ревью`. Наличие кода/API/кнопки не значит, что
пользовательский сценарий закрыт. Коммиты: `fbde96d` (Э0/Э1), `0474fa4` (Э2.1),
`069010f` (Э2.2–Э3.2), `f60ae10` (Э4), `4d21c8f` (Э5/Э6.2), `c50f7de` (Э6.1/Э6.3),
`ec01c01` (Э7 субагенты).

| Требование | Реализация | Проверка | Статус | Остаток |
|---|---|---|---|---|
| Сохраняемые id запуска/шага/вызова | `agent_runs/steps/tool_calls`, 0076 | `test_agent_journal.py` | проверено исполнителем | — |
| Намерение до действия, результат после | `record_call_proposed`/`_journal_call_outcome` | там же | проверено исполнителем | — |
| Явное `unknown` для прерванного вызова | `reconcile_orphaned_runs`, startup | `test_reconcile_*` | проверено исполнителем | — |
| Крупные результаты отдельно, диапазоны | `agent_tool_results`, `read_result_range` | `test_large_result_*` | проверено исполнителем | — |
| Структурированная история в контекст | `history_for_model`, `_recent_tool_context` | `test_history_is_branch_scoped` | проверено исполнителем | — |
| Сохраняемая очередь входящих | `agent_message_queue`, 0077 | `test_agent_queue.py` | принято независимым ревью | — |
| Идемпотентный приём | `(user_id, idempotency_key)`, 409 в другом чате | `test_enqueue_is_idempotent` | проверено исполнителем | — |
| Один исполнитель на задачу | CAS-claim + `SKIP LOCKED` | `test_claim_is_exclusive` | проверено исполнителем | — |
| Восстановление после рестарта | `reconcile_stale_queue`, лимит попыток | `test_reconcile_*` | проверено исполнителем | — |
| Unknown-исход не повторяется | `reconcile_stale_queue` → `unknown` | `test_restart_must_not_requeue_unknown_side_effect` | проверено исполнителем | — |
| Следующая задача не стартует при ожидании | `claim_next` исключает активные чаты | `test_waiting_confirmation_must_block_next_turn` | проверено исполнителем | — |
| Частичный ответ на контрольных точках | `partial_text` | `test_partial_answer_is_checkpointed` | проверено исполнителем | — |
| Расход ровно один раз, атомарно | `finish_run` (флаг + начисление) | `test_usage_recorded_once_and_not_lost` | проверено исполнителем | — |
| Независимая сессия исполнителя | `agent_queue.process_item` | `test_process_next_runs_and_persists` | проверено исполнителем | — |
| Отмена хранится на сервере | `cancel_item` + `/turns/{id}/cancel` + `POST /agent-runs/{id}/cancel` | `test_cancel_before_run_stops_execution`, `test_cancel_run_cancels_its_queue_item`, `test_cancel_terminal_run_is_a_noop`, `test_cancel_run_is_owner_scoped`, `useChatStream.test.ts` | проверено исполнителем | — |
| Отмена запуска на подтверждении | `cancel` отклоняет pending-tool и завершает запуск (`cancelled`) | `test_cancel_awaiting_run_rejects_pending_and_frees_chat` | проверено исполнителем | — |
| Отмена восстановленного запуска | `stop()` → `cancelRun`/`cancelTurn` (фронтенд) | `useChatStream.test.ts` | проверено исполнителем | живой прогон |
| Состояние и события запуска | `agent_events`, 0079, `GET /agent-runs` | `test_run_state_and_ordered_events` | проверено исполнителем | — |
| Полный догон событий | пагинация replay/drain | `test_terminal_stream_must_replay_all_events` | проверено исполнителем | — |
| Синхронизация второго клиента | фронтенд `useChatStream` + resume | `useChatStream.test.ts` | реализовано, проверено исполнителем (моки) | живой прогон двух клиентов |
| Активный запуск без локального состояния | `GET /conversations/{id}/active-run` + фронтенд | `test_active_run_is_discoverable_without_local_state`, `useChatStream.test.ts` | проверено исполнителем | живой прогон |
| Ключ отправки переживает перезагрузку | `localStorage` run/seq/key + переиспользование | `useChatStream.test.ts` | проверено исполнителем | живой потерянный ответ |
| Итоговое сообщение и токены запуска | `finish_run` в очереди | `test_queue_run_must_keep_usage_and_assistant_link` | проверено исполнителем | — |
| Вложения и «Флоу» через очередь | `attachment_ids` → привязка ровно этих вложений; flow + по-чатовые задачи | `test_turns_accept_attachments_and_bind_them`, `test_flow_chat_uses_the_durable_queue`, `useChatStream.test.ts` | проверено исполнителем | живой прогон |
| Ветка через durable-очередь | `POST /branches/{id}/turns` + `run_status` в исполнителе | `test_branch_turn_runs_durably_and_marks_status` | проверено исполнителем | живой прогон |
| Единая политика allow/ask/deny | `agent_permissions.evaluate` | `test_agent_permissions.py` | проверено исполнителем | жёсткий гейт на `files` |
| Plan/Act: «Сначала план» | `Conversation.plan_mode` (0088), `PLAN_MODE_INSTRUCTION`, гейт `_execute_tool_call`, кнопка утверждения в `PlanPanel` | `test_plan_mode.py`, `PlanPanel.test.tsx`, `ChatSettingsModal.test.tsx` | проверено исполнителем | живой прогон |
| Проектные разрешения с отзывом | `project_tool_permissions`, 0080, API+UI | `test_agent_permissions.py` | проверено исполнителем | — |
| `confirm: true` — не согласие | `tool_approval.action_arguments` | `test_agent_permissions.py` | проверено исполнителем | — |
| Продолжение после подтверждения | стоп на pending + `resume-*`, сохраняет ветку | `test_real_confirmation_pauses_stream_and_resumes`, `test_resume_keeps_the_branch_context` | проверено исполнителем | — |
| Единое рабочее пространство: поиск/чтение | `find_files`/`search_files`/`read_lines` | `test_file_search.py` | проверено исполнителем | — |
| Гидратация проект → песочница | `sandbox_import` (копирует текстовые файлы проекта в песочницу) | `test_sandbox_import.py` | проверено исполнителем | живой прогон |
| Гидратация песочница → проект | `sandbox_export` (создаёт/обновляет файл проекта) | `test_sandbox_import.py` | проверено исполнителем | живой прогон |
| Точная правка с проверкой содержимого | `edit_file` + `expected_sha256` | `test_file_search.py` | проверено исполнителем | цикл git/тестов, показ diff |
| Защита symlink | `_resolve_inside` | `test_resolve_inside_refuses_symlink_escape` (skip на Windows) | проверено исполнителем | прогон на Linux/PG |
| Единый сборщик запроса | `_append_thread_tail` | `test_context_*`, `test_chat.py` | проверено исполнителем | — |
| Инструкции проекта (`AGENTS.md`) | `project_instructions.py` | `test_project_instructions.py` | проверено исполнителем | команды/хуки |
| Бюджет контекста по блокам | `context_window.estimate_conversation_context` (`parts`: system/memory/recent/attachments/rules) | `test_context_window.py` | проверено исполнителем | — |
| Профили возможностей моделей | `/catalog-models` (`vision`/`inputs`/`outputs`), `models.dev` лимиты, `ModelCapabilities` | `test_catalog_models.py`, `ModelDiscovery.test.tsx` | проверено исполнителем | reasoning/tools-флаги |
| Краткий каталог скилов | ToolSpec (имя+описание+схема) + `list_skills`; инструкции — в коде, не в контексте | `test_skills.py` | реализовано для платформенных скилов | прогрессивные инструкции пользовательских скиллов |
| Субагенты: журнал и события родителю | `AgentRun(kind=subagent)` | `test_subagent_run_is_journaled` | реализовано, не проверено ревью | продолжаемые сессии, бюджет, отмена |
| Automations по времени | `scheduled_prompts`, 0081, `automations.run_scheduler_loop` (enqueue в durable-очередь) | `test_automations.py` | проверено исполнителем | события-триггеры, живой прогон |
| MCP-клиент | — | — | запланировано | реализовать |
| Браузер, карта репозитория, LSP | — | — | запланировано | реализовать |
| PostgreSQL-проверки (Э0) | guard, маркер, CI-job | `-m postgres` | принято независимым ревью | CI-job advisory |

## 3. Что уже реализовано и переиспользуется

Полный перечень с файлами — в §4. Ключевое:

- **Подтверждения как состояние.** `PendingTool` (`backend/app/models/pending_tool.py`),
  статусы `pending|executing|approved|rejected|failed|unknown`, идемпотентный claim,
  `mark_orphaned_executing` на старте (`backend/app/main.py:48`), stale-reconcile
  (`services/pending_tools.py`). Согласие — серверный объект `ToolApproval`, привязанный
  к пользователю, чату, инструменту и digest аргументов
  (`backend/app/services/tool_approval.py`); модельный `confirm: true` отбрасывается.
- **Ветки как сохраняемая сущность.** `ConversationBranch` с `run_status/started_at/
  finished_at` (`backend/app/models/chat.py`), изолированные сообщения `Message.branch_id`,
  отдельный сборщик контекста (`services/branches.py`).
- **Задачи устройства как durable-очередь.** `AgentTask` со статусами
  `queued|sent|running|ok|failed|cancelled`, `flush_queued` при подключении
  (`services/agents.py`, `services/device_routing.py`).
- **Журнал `tool_runs`** — человекочитаемый аудит (`models/tool_run.py`,
  `services/tool_runs.py`), не полная история исполнения.
- **SSE и события** `meta|delta|tool|done|error` (`api/routes/conversations.py`,
  `services/chat.py:549`).
- **Песочница и чекпоинты** (`services/code_sandbox.py`, `services/project_git.py`,
  `sandbox/server.py`), версии файлов проекта (`services/file_versions.py`).
- **ADR-0002**: очередь — состояние в БД, без отдельного движка (`docs/03-architecture/architecture.md`).

## 4. Подтверждённые разрывы

Разрывы подтверждены чтением кода и тестов; ссылки — на файл:строка.

### Э1. История исполнения
- Стрим привязан к HTTP: `if await request.is_disconnected(): break`
  (`backend/app/api/routes/conversations.py:336`), генератор закрывается — работа
  прекращается.
- Сообщение ассистента пишется **одним коммитом в конце** (`services/chat.py:990–1005`);
  частичный ответ теряется.
- «История» для модели — `_recent_tool_context` (`services/chat.py:1205`): 4 последних
  успешных `tool_runs`, обрезка 1800 символов, без аргументов, ошибок и ветки.
- `tool_runs` не хранит идентификаторы запуска/шага/вызова, ветку, намерение до действия
  и состояние `unknown` (`models/tool_run.py`).
- Крупные результаты живут как усечённый текст в `tool_runs.result` и как файл в
  песочнице (`services/chat.py:1167–1202`); диапазонного доступа нет.

### Э2. Не зависимое от браузера исполнение
- Серверной очереди хода нет; есть клиентская FIFO (`frontend/src/hooks/useChatStream.ts`)
  и `BackgroundTasks` для посты-задач.
- Учёт расхода — прямые инкременты без ключа идемпотентности
  (`services/usage_accrual.py`), повторная доставка удвоит.
- Запуск — один процесс uvicorn (`backend/docker-entrypoint.sh:5`, без `--workers`);
  защиты от нескольких процессов нет и не заявляется.
- Восстановление после рестарта есть только для `pending_tools`
  (`mark_orphaned_executing`) и извлечения файлов (`reconcile_stuck_extractions`).

### Э3. Синхронизация клиентов
- Клиент сам хранит очередь и статус; SSE не переотправляется, событий с номерами нет.
- Перезагрузка страницы очищает очередь; второе устройство не видит текущий ход.

### Э4. Разрешения
- Политики allow/ask/deny нет; есть `danger: safe|confirm|critical` + глобальный
  `auto_approve_skills`; `critical` не исполняется.
- Второй скрытый гейт `_confirm_gate` в обработчиках (`skills/handlers.py`) дублирует
  серверный механизм.
- Проектных разрешений с отзывом нет; ресурсная область (папка/проект) не выражается.

### Э5. Рабочее пространство
- Четыре независимых хранилища: файлы проекта/чата (`services/workspace.py`), песочница
  кода (`code_sandbox.py`), git-зеркало проекта (`project_git.py`), файлы устройства
  (MCP, read-only). Связи нет.
- Нет поиска по файлам/содержимому, чтения диапазонов с номерами строк, точных правок по
  диапазону; `read_file` (песочница) и `read_chat_file` (обезличенные вложения) — разные
  миры.
- Локальная песочница не защищена от symlink (`code_sandbox.py:402–406`), контейнер —
  защищён (`sandbox/server.py:112–120`).

### Э6. Контекст и поведение
- Пять независимых сборщиков запроса (`prepare_chat`, `_rebuild_chat_context`,
  `build_branch_context`, `role_chain`, summary/classify), дублирование легко расходится.
- Дубликаты ToolSpec: `_resolve_skills` и `_tool_specs` не дедуплицируют
  (`services/chat.py:1105`, `:1111`); для `curator` 49 описаний при 44 ключах.
- Оценка контекста не учитывает tool-результаты, план, оверлеи, изображения
  (`services/context_window.py:47`), обрезка идёт до дописывания блоков.
- Инструкции проекта — одно поле `projects.instructions`; `AGENTS.md` и вложенных
  областей нет; в цепочке/субагенте правила не подмешиваются.
- Профилей возможностей моделей нет; per-model cap работает только для
  OpenAI-compatible (`services/ai/factory.py:54`).

### Э7. Расширения
- MCP — только маршрутизация задач на устройство; MCP-клиент и write-путь отсутствуют.
- Субагент — разовый стрим в ветку без продолжения и доставки результата родителю.
- Автоматизации/хуки: с 2.7.21 есть пользовательские hooks проекта (`.synchro/hooks.json`, события `pre_tool`/`post_tool`/`stop`, аудит в `tool_runs`/журнале); встроенный хук «тесты перед коммитом»
  (`services/chat.py:1556`).

## 5. Целевая модель данных и интерфейсы

Добавляется аддитивно; существующие сущности не переписываются.

### 5.1. Сущности

| Сущность | Назначение | Ключевые поля |
|---|---|---|
| `agent_runs` | Принятая задача (ход пользователя) | `id`, `user_id`, `conversation_id`, `branch_id?`, `parent_run_id?`, `kind`, `status`, `model`, `provider_profile_id?`, `idempotency_key`, `attempts`, `max_attempts`, `last_seq`, `cancel_requested_at?`, `input_message_id?`, `assistant_message_id?`, `usage_*`, времена |
| `agent_steps` | Один ход модели внутри запуска | `id`, `run_id`, `index`, `status`, `finish_reason`, `usage_*`, `request_hash`, времена |
| `agent_tool_calls` | Один вызов инструмента | `id`, `run_id`, `step_id`, `call_index`, `provider_call_id?`, `skill_key`, `arguments`, `args_digest`, `decision` (allow/ask/deny), `permission_source`, `status` (proposed/awaiting/executing/ok/error/rejected/unknown/cancelled), `pending_tool_id?`, `result_ref?`, `error?`, `exit_code?`, времена |
| `agent_tool_results` | Крупные результаты по ссылке | `id`, `tool_call_id`, `size`, `sha256`, `storage_key`, `preview`, `mime` |
| `agent_events` | Упорядоченный журнал для клиентов | `id`, `run_id`, `seq`, `type`, `payload`, `created_at`, UNIQUE(`run_id`,`seq`) |
| `agent_message_queue` | Сохраняемая очередь входящих | `id`, `user_id`, `conversation_id`, `run_id?`, `content`, `attachment_ids`, `mode` (enqueue/refine), `idempotency_key`, `status`, `attempts`, `claimed_at`, `claimed_by`, времена |
| `project_tool_permissions` | Разрешения проекта с отзывом | `id`, `project_id`, `user_id`, `skill_key`/`action`, `resource_pattern`, `decision` (allow/ask/deny), `created_at`, `revoked_at?`, UNIQUE(`project_id`,`skill_key`,`resource_pattern`) |
| `scheduled_prompts` | Отложенные/повторяющиеся поручения (Э7) | `id`, `user_id`, `conversation_id`, `created_by` (user/assistant), `title`, `content`, `model?`, `interval_seconds?` (NULL = одноразово), `next_run_at`, `last_run_at?`, `enabled`, времена |

Повторно используются: `pending_tools` (единственная точка решения по подтверждению),
`agent_tasks` (устройства), `ConversationBranch.run_status` (дочерние сессии),
`tool_runs` (человекочитаемый аудит, может писаться параллельно), `audit_log`.

### 5.2. Статусы запуска

`queued → running → (awaiting_confirmation | awaiting_input) → running → done | failed |
cancelled | unknown`. `unknown` для запуска означает: исполнение началось, итог потерян
(рестарт/сбой), автоматически не повторяется.

### 5.3. HTTP/SSE (набросок, не заморожен)

- `POST /conversations/{id}/turns` — принять сообщение идемпотентно по
  `Idempotency-Key`; ответ `{run_id, queue_item_id, status, queue_position}`; не запускает
  генерацию в рамках запроса. **Реализовано (Э2.1).**
- `GET /conversations/{id}/turns` и `POST /conversations/{id}/turns/{item_id}/cancel` —
  очередь и durable-отмена. **Реализовано (Э2.1).**
- `GET /agent-runs/{run_id}` — текущее состояние (для второго устройства и синхронизации).
  **Реализовано (Э3.1).**
- `GET /agent-runs/{run_id}/events?after=seq` — события после номера (для восстановления).
  **Реализовано (Э3.1).**
- `GET /agent-runs/{run_id}/stream` — SSE-проекция (с `Last-Event-ID`). **Реализовано
  (Э3.1).**
- `GET|PUT|DELETE /projects/{id}/permissions` — просмотр, выдача, отзыв. План (Э4).

Инварианты событий: `seq` монотонен в рамках запуска, БД — источник истины, SSE —
проекция; потеря события не оставляет неверный статус, клиент догоняет по `after=seq`.

### 5.4. Правила исполнения

- **Намерение до побочного действия, результат после.** `agent_tool_calls` создаётся со
  статусом `proposed/executing` до вызова, результат/ошибка пишутся после; обрыв
  переводит вызов в `unknown`.
- **Неизвестный исход не повторяется автоматически.** Решение принимает пользователь;
  повтор — только явным новым вызовом.
- **Дедупликация расхода** по ключу `(run_id, step_id)`; повторная доставка события не
  начисляет дважды, реальный повторный вызов модели — новый `step_id`.
- **Один исполнитель на запуск.** CAS-claim в БД; см. §7.
- **Изоляция ветки:** история шагов, вложения, tool-результаты, план фильтруются по
  `branch_id`, если запуск ветки.
- **Разрешения:** решение `allow/ask/deny` вычисляется сервером до действия; `confirm:
  true` модели не является согласием; подтверждение привязано к `args_digest`.

## 6. Миграция данных, включение и откат

- **Миграция аддитивная.** Новые таблицы; старые `messages`, `tool_runs`, `pending_tools`,
  `agent_tasks`, `conversations` не меняются. Backfill и восстановление вызовов из старого
  текста **не выполняются** — старые чаты открываются как есть.
- **Совместимость.** Пока механизм выключен, работает текущий путь. Новый путь
  активируется флагом; при выключенном флаге журнал не заполняется и контекст
  собирается как сейчас.
- **Включение.** Флаги в `Settings`: `agent_journal_enabled`, `agent_message_queue_enabled`,
  `agent_sync_enabled`, `agent_permissions_enabled` (имена уточняются на этапе).
  Включаются по среде, без правки кода.
- **Откат.** Выключение флага возвращает прежнее поведение; откат этапа — revert
  доменного коммита; миграции аддитивные, downgrade удаляет только новые таблицы,
  пользовательские данные старых сущностей не затрагиваются.

## 7. Защита от параллельного исполнения

- **CAS-claim.** `UPDATE agent_runs SET status='running', executor_id=:id WHERE id=:r AND
  status='queued'`; выигравший исполняет, остальные получают текущее состояние.
- **Индекс/ограничение.** Не более одного активного запуска на чат (partial unique index
  по `conversation_id` для `status IN ('running','awaiting_confirmation','awaiting_input')`).
  Сообщение во время активности не создаёт второй запуск: это `refine` на безопасной
  границе или `enqueue`.
- **Очередь.** На PostgreSQL — `SELECT ... FOR UPDATE SKIP LOCKED`; `agent_message_queue`
  хранит входящие.
- **Схема запуска.** Поддерживается один backend-процесс (`docker-entrypoint.sh`). Если
  включённая очередь обнаружит многопроцессный запуск (`UVICORN_WORKERS`/`--workers`),
  сервис должен явно сообщить о неподдерживаемой конфигурации и не стартовать с
  включённым новым механизмом. Локальные in-process блокировки не считаются защитой
  нескольких процессов.
- **Восстановление.** На старте запуски в `running` без heartbeat старше порога
  переводятся в `unknown`/`failed` по политике; попытки ограничены `attempts/max_attempts`.

## 8. Поставки по этапам

Даты не назначаются. Каждая поставка — отдельный коммит с тестом, документами и откатом.

### Э1. История исполнения
- **Э1.1 Журнал исполнения (без смены поведения модели). — реализован.** Таблицы
  `agent_runs`, `agent_steps`, `agent_tool_calls`, `agent_tool_results`; запись намерения и
  результата в tool loop; `unknown` при обрыве/рестарте; крупные результаты отдельно.
  Включается флагом `agent_journal_enabled` (по умолчанию выключен).
  Проверка: `test_agent_journal.py`, миграция `0076` в `test_migrations.py`.
- **Э1.2 Структурированная история в контекст модели. — реализован.** Сбор истории из
  журнала с аргументами, результатами и ошибками, с фильтром ветки; `tool_runs` — фолбэк.
  Проверка: следующий ход получает предыдущий вызов и результат; результаты соседней
  ветки не попадают; старые чаты читаются.

### Э2. Исполнение независимо от браузера
- **Э2.1 Запуск как сущность. — реализован.** `agent_runs` + `agent_message_queue`,
  идемпотентный приём, CAS-claim, отдельная сессия БД исполнителя, фоновый цикл и
  восстановление зависших claim; флаг `agent_message_queue_enabled` (по умолчанию
  выключен, требует журнала).
  Проверка: закрытие браузера не останавливает запуск; повторный POST не создаёт второй
  запуск; два конкурентных запроса — один исполнитель (`test_agent_queue.py`).
- **Э2.2 Восстановление и отмена. — реализован.** Возврат зависших claim с ростом
  `attempts` и переводом в `failed` после лимита; `cancel` хранится в БД; частичный ответ
  сохраняется на границах раундов (`partial_text`) и очищается при завершении; расход
  начисляется один раз (`usage_recorded`). Ошибка подготовки помечает элемент `failed`.
  Проверка: рестарт не теряет шаги; отмена сохраняется; расход не удваивается; внешний
  инструмент с `unknown` не повторяется.

### Э3. Синхронизация клиентов
- **Э3.1 Состояние и события. — реализован.** `agent_events` с монотонным `seq`;
  `GET /agent-runs/{id}`, `GET /agent-runs/{id}/events?after=`, SSE
  `GET /agent-runs/{id}/stream` с `Last-Event-ID` (сначала сохранённые, затем живые).
  Проверка: второе устройство видит ход и ожидание подтверждения; потеря события не
  оставляет неверный статус (догон по `seq`). Очередь в интерфейсе — Э3.2.
- **Э3.2 Очередь на сервере.** Перенос клиентской очереди в `agent_message_queue`,
  различие `refine`/`enqueue`.
  Проверка: очередь переживает перезагрузку; потеря соединения при отправке не теряет и
  не дублирует.

### Э4. Разрешения и продолжение
- **Э4.1 Единая политика. — реализован.** Резолвер allow/ask/deny по инструменту, ресурсу
  (папка-префикс), проекту и каталогу; `confirm: true` модели не согласие; `critical`
  остаётся запрещённым. Второй `_confirm_gate` в обработчиках сохранён как локальная
  защита, но решение принимает сервер.
  Проверка: разрешение одной папки не открывает соседние; подделка аргументов не обходит
  политику (`test_agent_permissions.py`).
- **Э4.2 Проектные разрешения. — backend реализован.** `project_tool_permissions`,
  `GET/PUT/DELETE /projects/{id}/permissions`, отзыв с сохранением аудита; UI — отдельная
  поставка.
  Проверка: отзыв блокирует последующие действия; двойное подтверждение не повторяет
  действие.
- **Э4.3 Продолжение после решения. — реализован.** Ход останавливается на подтверждении:
  запуск остаётся `awaiting_confirmation`, после approve создаётся продолжение (при
  включённой очереди), отказ переводит запуск в `failed`.
  Проверка: сквозной тест реального стрима с confirm-скилом → approve → продолжение
  (`test_agent_resume.py`).

### Э5. Рабочее пространство
- **Э5.1 Корень и место исполнения.** Явный workspace и реестр мест (файлы проекта,
  песочница, устройство) без слияния хранилищ; гидратация проекта в песочницу по
  правилам.
- **Э5.2 Поиск, чтение, правка. — реализованы поиск/чтение и точная правка.**
  `find_files` (glob), `search_files` (по содержимому с номерами строк), `read_lines`
  (диапазон), `edit_file` (одна уникальная строка, `expected_sha256` против конфликта),
  проверки traversal и symlink. Цикл «команда → тесты → сборка → git → откат» — из
  существующего кодового режима. **Гидратация проект ↔ песочница реализована** скилами
  `sandbox_import` (копирует текстовые файлы проекта в песочницу, бинарные и слишком
  большие пропускает) и `sandbox_export` (создаёт новый файл только под известным текстовым
  расширением или с `overwrite=true` обновляет существующий **текстовый** файл; бинарные
  расширения и перезапись бинарного файла запрещены; в чате без проекта отказывает, чтобы не
  нарушать изоляцию).
- **Э5.3 Цикл команд.** Тесты/сборка/git/откат, таймауты, отмена, полные логи; откат не
  уничтожает незакоммиченное.
  Проверка Э5: на тестовом проекте «найти → прочитать → изменить → проверить →
  исправить → показать → откатить»; внешнее изменение файла не затирается молча.

### Э6. Контекст и поведение
- **Э6.1 Единый сборщик запроса. — реализован (хвостовые блоки).** История инструментов,
  план, режим исследования, платформенные подсказки и оверлеи собираются одним помощником
  для обычного запроса и повтора после сжатия. Учёт бюджета контекста по блокам — далее.
- **Э6.2 Инструменты:** дедупликация реализована (один ToolSpec на ключ); доступность по
  роли/устройству/политике — через Э4 и существующие гейты `executors`.
- **Э6.3 Скиллы и инструкции. — частично.** Обнаружение `AGENTS.md`/`CLAUDE.md` и вложенных
  областей реализовано; платформенные скиллы отдаются модели кратко (ToolSpec: имя,
  описание, схема) с `list_skills`, а полные инструкции живут в коде и в контекст не
  попадают. Бюджет контекста по блокам (`context_window`) и обзор возможностей моделей
  (`/catalog-models`: `vision`/`inputs`/`outputs`, лимиты из `models.dev`, компонент
  `ModelCapabilities`) реализованы. Осталось: прогрессивные инструкции пользовательских
  скиллов (краткий каталог + подгрузка полного тела по необходимости) и флаги
  reasoning/tools у моделей.
  Проверка: нет дублей ToolSpec; оценка совпадает со сборкой; инструкции не повышают
  права; сжатие не удаляет старую историю.

### Э7. Расширения и фон
Последовательные отдельные поставки. **Реализовано:** запуск субагента журналируется как
`AgentRun(kind=subagent)` с потоком событий `role`, поэтому родитель/второй клиент видит
его результат без ручного опроса; **автоматизации по времени** (`scheduled_prompts` +
планировщик на durable-очереди) — флаги `automation_enabled` + очередь. Дальше: MCP-клиент
(обнаружение, авторизация, изменения каталога, разрешения); продолжаемые сессии субагентов
с бюджетом и отменой; перевод цепочек ролей на общий исполнитель; триггеры по событиям;
программное соединение инструментов; браузер, карта репозитория, LSP. Каждая — с проверкой
пользовательского сценария, а не наличия схемы/кнопки.

### Plan/Act (этап 9, 1.100.0)

- **Флаг чата.** `conversations.plan_mode` (bool, default false), миграция
  `0088_conversation_plan_mode`; отдаётся в `ConversationRead`, меняется через
  `ConversationUpdate` / `PATCH /conversations/{id}` так же, как `research_mode`. Сервер
  сам режим не выключает.
- **Инструкция.** При `plan_mode=true` в системный контекст (`_append_thread_tail`, общий
  путь `prepare_chat` и `_rebuild_chat_context` после сжатия) добавляется
  `PLAN_MODE_HEADER = "Режим планирования:"` и `PLAN_MODE_INSTRUCTION`: изучать материалы
  только чтением, составить пошаговый план, вызвать `update_plan`, кратко описать план и
  остановиться до утверждения. В plan mode `update_plan` предлагается модели в любом чате,
  даже если роль его не перечисляет.
- **Жёсткий гейт.** В общем пути исполнения инструментов `_execute_tool_call` (до проверки
  подтверждений и политики allow/ask/deny) при `plan_mode=true` разрешены только
  read-only скиллы из `PLAN_MODE_READ_ONLY_SKILLS` (`get_current_time`, `list_skills`,
  `list_presets`, `list_models`, `list_projects`, `list_project_chats`,
  `get_chat_settings`, `list_files`, `find_files`, `search_files`, `read_lines`,
  `read_chat_file`, `search_documents`, `search_history`, `search_notes`, `list_tasks`,
  `get_task`, `list_task_lists`, `list_events`, `list_goals`, `doc_read`,
  `spreadsheet_read`, `web_search`, `research`, `fetch_url`, `update_plan`). Остальные
  вызовы (включая safe-мутации `create_task`/`create_note`/`doc_generate`/`generate_image`,
  `doc_edit`/`spreadsheet_edit`/`run_python`) не выполняются и возвращают обычный результат
  инструмента с ошибкой: «Режим планирования: действие «X» доступно после утверждения
  плана. Составь план через update_plan и дождись утверждения». Вызов пишется в
  `tool_runs`/журнал/SSE как `status="error"`, `PendingTool` не создаётся, ход не падает и
  побочных эффектов нет. Гейт работает и в обычном стриме, и в durable-очереди (общий
  `_execute_tool_call`).
- **Утверждение.** В `PlanPanel` при `plan_mode` и непустом плане (и не в read-only split
  view) показывается кнопка «Утвердить план и выполнить» с подписью «До утверждения
  доступно только чтение». Клик: `PATCH /conversations/{id} {plan_mode: false}`, затем
  отправка обычного сообщения «План утверждён — выполняй» существующим send-путём; ошибка
  PATCH показывается, сообщение не отправляется. После выключения режима работают обычные
  подтверждения (`confirm` → карточка) и правила `allow/ask/deny` — они не переписаны.
- **Файлы/тесты.** `models/chat.py`, `schemas/chat.py`, `services/conversations.py`,
  `services/chat.py`, миграция `0088`; `frontend/src/components/chat/{PlanModeToggle,
  PlanPanel,ChatSettingsModal}.tsx`, `pages/ChatPage.tsx`, `hooks/usePlanApproval.ts`,
  i18n RU/EN; `backend/tests/test_plan_mode.py`, `PlanPanel.test.tsx`,
  `ChatSettingsModal.test.tsx`.

## 9. Владение файлами

Правило `workflow.md` §4.4: один файл — один владелец на заход; пересекающиеся файлы
меняются последовательно или через заранее согласованные точки расширения.

| Этап | Основные файлы |
|---|---|
| Э1 | `backend/app/models/{chat,tool_run}.py`, `services/{chat,tool_runs,conversations}.py`, `api/routes/conversations.py`, `schemas/chat.py`, `alembic/versions/*` |
| Э2 | `backend/app/services/{chat,usage_accrual}.py`, новые `services/agent_queue.py`, `models/agent*.py`, `core/config.py`, `docker-entrypoint.sh` |
| Э3 | `api/routes/conversations.py`, `services/agent_events.py`, `frontend/src/hooks/useChatStream.ts`, `pages/ChatPage.tsx`, `api/endpoints.ts` |
| Э4 | `services/tool_approval.py`, `services/pending_tools.py`, `services/chat.py`, `skills/{catalog.yaml,registry.py}`, `models/{pending_tool,project}.py`, `frontend/src/hooks/useToolConfirmations.ts` |
| Э5 | `services/{workspace,code_sandbox,project_git,file_versions}.py`, `skills/handlers.py`, `sandbox/server.py`, `desktop/*` |
| Э6 | `services/chat.py`, `services/{memory,context_window,context_compaction}.py`, `models_catalog.py`, `catalog/*.yaml` |
| Э7 | `services/{agents,device_routing,role_chain,automations}.py`, `models/automation.py`, `api/routes/automations.py`, `desktop/*`, `capabilities/*` |
| Plan/Act | `models/chat.py`, `schemas/chat.py`, `services/{chat,conversations}.py`, `alembic/versions/0088_conversation_plan_mode.py`, `frontend/src/components/chat/{PlanModeToggle,PlanPanel,ChatSettingsModal}.tsx`, `pages/ChatPage.tsx`, `hooks/usePlanApproval.ts` |

Общие файлы, требующие сериализации: `services/chat.py`, `api/routes/conversations.py`,
`models/chat.py`, `skills/catalog.yaml`, `core/config.py`, `frontend/src/pages/ChatPage.tsx`,
`frontend/src/api/{endpoints,types}.ts`. Целевое разбиение из `refactoring-plan.md` §3
(`services/chat/*`, `skills/handlers/*`) учитывать заранее, чтобы не закреплять имена,
которые всё равно будут разделены.

## 10. Риски и открытые вопросы

1. **Замороженный 2.6.7** явно запрещает серверное хранение очереди отправки; нужен новый
   контракт, заменяющий этот пункт, а не правка 2.6.7.
2. **ADR-0002** («состояние в БД, без движка») совместим с планом, но требует явной
   схемы запуска и честной формулировки про один процесс.
3. **`critical`** сейчас не исполняется; если политика обещает такие действия, нужен
   легальный путь подтверждения.
4. **PG-проверки не готовы** (тесты на SQLite): блокировки и конкурентность Э2/Э4 нельзя
   доказать без этапа 1.1 из `refactoring-plan.md`.
5. **UI-полномочия:** подсветка опасности и подтверждения должны опираться на политику, а
   не на список `delete_file`.
6. **Хуки и MCP** — новые механизмы, а не расширение существующего API.
7. **Расхождения документации и кода** (лимиты tool loop, bwrap vs per-uid, «оркестрации
   нет») стоит устранить до заморозки.
8. **Очередь (Э2.1)**: вложения и чаты «Флоу» теперь поддерживаются; `refine` — нет;
   многопроцессный запуск с включённым флагом отклоняется на старте.
9. **Остаточные ограничения Э2–Э3:** при requeue очередь создаёт новый запуск, поэтому
   узкое окно «начислено, но статус не записан» теоретически может начислить расход
   дважды; SSE-догон пагинирован (без жёсткого потолка в 1000 событий). По-чатовые задачи
   (сводка, сжатие «Флоу», название) исполнитель запускает inline в своём единственном
   цикле — это влияет на пропускную способность, не на корректность; интерактивный путь
   делает то же фоновой задачей.

## 11. Проверки и откат

- TDD: сначала воспроизводящий красный тест, затем реализация.
- PostgreSQL обязателен для блокировок, конкурентных запросов и миграций (после Э0).
- Регрессия: обычный чат, Flow, ветки, файлы, подтверждения, расход, устройства.
- Независимое ревью; автор не принимает свою правку.
- Документы, `CHANGELOG.md` и `VERSION` — в том же коммите, что и изменение поведения.
- Откат — через флаг и revert; данные новых таблиц не удаляются выключением механизма.

## 12. Ближайшая предлагаемая поставка

**Э0. Проверки на PostgreSQL** (инфраструктурная, из `refactoring-plan.md` шаг 1.1) —
**реализован в 1.56.0**: фикстуры с URL из окружения, маркер `postgres`, миграционный
round-trip, guard тестовой БД, advisory-job в CI. Локальный прогон на PostgreSQL 16:
`86 passed`.

**Э1.1/Э1.2** (журнал исполнения и структурированная история) — **реализованы в 1.56.0**
за флагом `agent_journal_enabled`.

**Текущий прогресс (1.68.0).** Реализованы (за флагами `agent_journal_enabled` /
`agent_message_queue_enabled`): Э1 (журнал), Э2 (durable-очередь), Э3 (состояние/события,
sync второго клиента, потерянный ответ, серверная отмена, вложения/ветки/Флоу через
очередь), Э4 (разрешения allow/ask/deny, проектные, продолжение после подтверждения),
часть Э5 (поиск/чтение/правка, защита symlink, гидратация проект↔песочница),
часть Э6.1/Э6.2 (единый сборщик, дедупликация ToolSpec) и часть Э7 (журнал субагентов).

Осталось по порядку: **Э5.1 Э5.3** (реестр мест исполнения; цикл команд/тестов/сборки/git/
откат уже есть в кодовом режиме — свести и покрыть проверкой), **Э6.3** (краткий каталог
скилов с полными инструкциями по необходимости, профили возможностей моделей, бюджет
контекста по блокам), затем остаток **Э7** (продолжаемые сессии субагентов с бюджетом и
отменой, MCP-клиент, автоматизации по времени/событиям, браузер/карта репозитория/LSP).
Другие этапы не начинать до приёмки предыдущей поставки.
