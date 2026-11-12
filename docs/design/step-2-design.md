# Шаг 2.1 — проекты, пресеты и роли: записка архитектора

> Статус: реализован и принят (2026-11-06). Менять — только через распорядителя.

## 1. Что входит в 2.1

- Каталог **12 пресетов** и **16 ролей** из `../roadmap.md`, разделы 7.5–7.6.
- Проекты: создание, список, просмотр, изменение, удаление.
- Привязка чатов к проекту и роли.
- Интерфейс: проекты, создание проекта, карточка проекта, чат проекта.

Не входит (Шаг 2.2): скилы, function calling, подтверждения опасных действий, журнал
выполнения. В 2.1 роль — это инструкция и набор будущих скилов, но инструменты ещё не
вызываются.

## 2. Каталог: YAML, а не таблицы

Каталог пресетов и ролей — встроенный и только для чтения:

```
backend/app/catalog/presets.yaml
backend/app/catalog/agents.yaml
```

Причина: это правила и тексты, а не пользовательские данные. Пользовательские пресеты и
роли — Шаг 2.3.

### 2.1. `presets.yaml`

```yaml
- key: personal_assistant
  name: "Личный помощник"
  description: "Планы, напоминания, бытовые задачи и черновики писем."
  instructions: |
    Правила проекта...
  default_agent_keys: [curator, secretary, documentalist]
```

Обязательные поля: `key`, `name`, `description`, `instructions`, `default_agent_keys`.
`key` — латиница, цифры, `_`, до 64 символов.

### 2.2. `agents.yaml`

```yaml
- key: curator
  name: "Куратор"
  description: "Планирует, задаёт вопросы и проверяет результат."
  system_prompt: |
    Ты куратор проекта...
  model_tier: reasoning
  skills: []
```

Обязательные поля: `key`, `name`, `description`, `system_prompt`, `model_tier`, `skills`.
`model_tier`: `reasoning`, `code`, `fast`, `analysis`. Конкретная модель выбирается
настройками проекта/чата, а не жёстко в YAML.

### 2.3. Загрузка

- `load_presets()` / `load_agents()` читают YAML один раз при старте и кэшируют.
- Ошибка в YAML останавливает запуск с понятным сообщением.
- `agent_key` в пресете обязан существовать; проверяется при загрузке.
- Ключи уникальны.

## 3. База данных (миграция `0005_projects`)

### 3.1. `projects`

| Поле | Тип | Правила |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | FK `users.id`, cascade, индекс |
| `name` | string(120) | не пустое |
| `description` | text | nullable |
| `preset_key` | string(64) | ключ из каталога |
| `default_agent_key` | string(64) | входит в `agent_keys` |
| `agent_keys` | JSON | список ключей ролей, минимум 1 |
| `created_at`, `updated_at` | timestamps | как у остальных таблиц |

Индексы: `(user_id, updated_at)`.

### 3.2. `conversations`

Добавить:

| Поле | Тип | Правила |
|---|---|---|
| `project_id` | UUID nullable | FK `projects.id`, `ON DELETE SET NULL`, индекс |
| `agent_key` | string(64) nullable | роль из каталога |

Старые чаты остаются без проекта. Удаление проекта не удаляет историю: чаты становятся
обычными чатами хаба.

## 4. API (база `/api/v1`)

### 4.1. Каталог

| Метод | Путь | Ответ |
|---|---|---|
| GET | `/presets` | `{items: Preset[]}` |
| GET | `/agents` | `{items: Agent[]}` |

```ts
type Preset = {
  key: string; name: string; description: string; instructions: string;
  default_agent_keys: string[];
};
type Agent = {
  key: string; name: string; description: string; model_tier: string;
  skills: string[];
};
```

Каталог доступен только после входа.

### 4.2. Проекты

| Метод | Путь | Тело | Ответ |
|---|---|---|---|
| GET | `/projects` | — | `{items: Project[]}` |
| POST | `/projects` | `ProjectCreate` | `201 ProjectDetail` |
| GET | `/projects/{id}` | — | `ProjectDetail` |
| PATCH | `/projects/{id}` | `ProjectUpdate` | `ProjectDetail` |
| DELETE | `/projects/{id}` | — | `204` |

```ts
type ProjectCreate = {
  name: string; description?: string | null; preset_key: string;
  agent_keys?: string[]; default_agent_key?: string;
};
type ProjectUpdate = Partial<ProjectCreate>;
type Project = {
  id: string; name: string; description: string | null; preset_key: string;
  default_agent_key: string; agent_keys: string[]; conversation_count: number;
  created_at: string; updated_at: string;
};
type ProjectDetail = Project & { preset: Preset; agents: Agent[] };
```

Правила:

- `name` обрезается, 1–120 символов.
- `preset_key` обязателен при создании и должен существовать.
- `agent_keys` по умолчанию — `default_agent_keys` пресета.
- Если `agent_keys` не содержит `default_agent_key`, роль добавляется.
- Неизвестные ключи — `422`.
- Пользователь видит и меняет только свои проекты; чужой проект — `404`.
- `DELETE` не удаляет чаты, только отвязывает их (`project_id`, `agent_key` и собранный
  `system_prompt` сбрасываются).
- Повторная передача текущего `preset_key` не считается сменой пресета и не трогает роли.
- Реальная смена `preset_key` без `agent_keys` сбрасывает роли на дефолты нового пресета.
- При смене пресета промпт всех чатов проекта пересобирается; при удалении роли из
  `agent_keys` чаты с этой ролью переназначаются на роль по умолчанию.
- `conversation_count` считает только активные (неархивные) чаты.

### 4.3. Чаты

`ConversationCreate` получает необязательные `project_id` и `agent_key`.

`ConversationRead` получает `project_id`, `agent_key`, `project_name`.

`GET /conversations` получает фильтр `project_id`.

Правила:

- `project_id` должен принадлежать пользователю, иначе `404`.
- `agent_key` должен входить в `project.agent_keys`, иначе `422`.
- Если проект задан, а роль нет — берётся `project.default_agent_key`.
- Чат проекта всегда работает по промпту пресета и роли: внешний `system_prompt` при
  создании и PATCH игнорируется, а смена роли пересобирает промпт.
- В собранный промпт входит инструкция отвечать на языке пользователя (RU/EN).
- Модель чата по умолчанию остаётся из настроек; позже пресет сможет её переопределять.

## 5. Интерфейс 2.1

- Пункт **«Проекты»** в боковом меню.
- `/projects` — карточки проектов, кнопка «Новый проект», пустое состояние.
- Создание проекта: имя, описание, пресет, роли (чекбоксы, по умолчанию из пресета).
- `/projects/:id` — карточка проекта: пресет, роли, список чатов, «Новый диалог».
- Чат проекта: в шапке видно проект и роль; можно сменить роль из доступных.
- Обычный хаб чатов остаётся; чаты проекта помечаются названием проекта.
- Язык RU/EN — все новые строки в каталогах переводов.

## 6. Критерии приёмки 2.1

- Создаётся проект с пресетом и ролями.
- Проект открывается, роли видны, чат создаётся внутри проекта.
- Чат показывает проект и роль; история ищется.
- Удаление проекта не удаляет чаты.
- Чужой проект недоступен.
- Тесты, `ruff`, `typecheck`, сборка зелёные.
- Живые вызовы моделей не требуются: провайдер `mock`.
