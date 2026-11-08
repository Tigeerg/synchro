# Шаг 2.2 — скилы и вызов инструментов: записка архитектора

> Статус: контракт заморожен. Шаг 2.2 реализован и принят (2026-11-06); полный сценарий
> подтверждений и native tools — 2.2.1.

## 1. Цель

Агент проекта умеет не только отвечать текстом, но и **попросить выполнить безопасное
действие**: найти по истории, показать чаты проекта, получить время. Сервер выполняет
скил и возвращает результат модели, после чего она отвечает пользователю.

Опасные действия (запись, удаление, запуск программ) в 2.2 **не включаем**. Для них
заранее проектируем уровень `confirm`, но первые скилы только `safe`.

## 2. Скилы как YAML + код-обработчик

```
backend/app/skills/catalog.yaml
backend/app/skills/handlers.py
```

```yaml
- key: search_history
  name: "Поиск по истории"
  description: "Найти сообщения пользователя по словам."
  danger: safe
  input_schema:
    type: object
    properties:
      query: {type: string, description: "Что искать"}
      limit: {type: integer, minimum: 1, maximum: 20, default: 5}
    required: [query]
```

- `danger`: `safe` | `confirm` | `critical`.
- `input_schema` — JSON Schema для модели.
- Обработчик — функция `async def handler(context, args) -> SkillResult`.
- Неизвестный скил или неверные аргументы — понятная ошибка, не падение чата.
- В 2.2 включены только:
  - `search_history` — поиск по сообщениям пользователя (read-only);
  - `list_project_chats` — список чатов текущего проекта (read-only);
  - `get_current_time` — текущее время сервера (read-only, для проверки цикла).

Агенты получают скилы в `agents.yaml` (`skills: [...]`). По умолчанию:
- `search_history` — Куратор, Документалист, Исследователь, Ревьюер;
- `list_project_chats` — Куратор;
- `get_current_time` — Куратор.

### 2.1. Управление своим чатом (0.35.0)

Ассистент может менять настройки **текущего** чата (danger `safe`, всегда доступны, в
дополнение к скилам роли, и в чатах без агента):
- `get_chat_settings` — прочитать заголовок, модель, пресет, проект, pin/archive;
- `rename_chat` — переименовать (1..200 символов);
- `set_chat_preset` — выставить пресет (валидный ключ каталога);
- `set_chat_model` — сменить модель (валидация по провайдеру чата);
- `set_chat_pinned` / `set_chat_archived` — закрепить/архивировать.

Ограничения: только свой чат (скоуп по `user_id`), нельзя менять `project_id` и режим
`flow`; ошибки — понятным текстом, без падения чата.

## 3. Контракт провайдера

Добавляем инструменты в общий интерфейс, не ломая вызовы без инструментов:

```python
@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]

@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON string

def stream(messages, model, tools: Sequence[ToolSpec] = ()) -> AsyncIterator[ProviderChunk]
async def complete(messages, model, tools: Sequence[ToolSpec] = ()) -> ProviderResult
```

- `ProviderChunk.tool_calls: tuple[ToolCall, ...] = ()`.
- `ProviderResult.tool_calls: tuple[ToolCall, ...] = ()`.
- `ProviderMessage` расширяем:
  - `tool_call_id: str | None = None` — для ответа инструмента;
  - `name: str | None = None` — имя скила;
  - `tool_calls: tuple[ToolCall, ...] = ()` — для assistant-сообщения с вызовами.
- Без инструментов поведение прежнее.

### 3.1. Поддержка провайдеров в 2.2

- **Mock** — поддержка обязательна для тестов: по спец-сообщению возвращает tool call.
- **OpenAI-compatible** — полноценно: `tools`, `tool_choice: auto`, потоковые
  `delta.tool_calls`, ответы `role=tool`.
- **Gemini/Anthropic** — в 2.2 принимают `tools`, но если модель просит инструмент,
  возвращают понятную ошибку «прямой провайдер пока не поддерживает инструменты».
  Полная поддержка — 2.2.1, чтобы не задерживать рабочий цикл на mock/OpenAI.

## 4. Цикл выполнения

1. Сервер собирает контекст и список `ToolSpec` из ролей агента.
2. Вызывает провайдера.
3. Если пришли `tool_calls`:
   - для каждого `safe`-скила: проверить аргументы, выполнить, записать `tool_runs`,
     добавить в контекст assistant-сообщение с вызовами и tool-ответы;
   - отдать SSE-события `tool` (`start`/`done`/`error`);
   - повторить вызов, максимум 5 раундов.
4. Финальный текст сохраняется в `messages` как обычно.
5. Промежуточные tool-сообщения в `messages` не сохраняются: история чата остаётся
   текстовой, а следы действий — в `tool_runs`.

Для `confirm`/`critical` скилов в 2.2 возвращаем ошибку «требуется подтверждение»
и не выполняем. Полный сценарий подтверждения — 2.2.1.

## 5. База данных (миграция `0006_tool_runs`)

`tool_runs`:

| Поле | Тип |
|---|---|
| `id` | UUID PK |
| `user_id` | UUID FK users, cascade, индекс |
| `conversation_id` | UUID FK conversations, cascade, индекс |
| `skill_key` | string(64) |
| `arguments` | JSON |
| `result` | text nullable |
| `status` | string(20): `ok`, `error`, `pending` |
| `error` | text nullable |
| `created_at`, `completed_at` | timestamps |

## 6. API

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/skills` | список доступных скилов (key, name, description, danger) |
| GET | `/conversations/{id}/tool-runs` | журнал действий чата |

SSE-событие `tool`:

```text
event: tool
data: {"phase":"start","skill":"search_history","status":"running"}

event: tool
data: {"phase":"done","skill":"search_history","status":"ok","summary":"найдено 3"}
```

Ошибка скила не рвёт ответ: модель получает текст ошибки и может объяснить пользователю.

## 7. Интерфейс 2.2

- В чате проекта показывать компактную строку «Инструмент: поиск по истории — готово».
- В карточке проекта/роли показать список доступных скилов.
- Опасные скилы — с замком и пометкой «потребует подтверждения» (когда появятся).
- Все строки — в каталогах RU/EN.

## 8. Критерии приёмки 2.2

- На вопрос «что мы решали про X?» агент вызывает `search_history`, получает результат
  и отвечает по нему.
- В чате видно, что инструмент использован.
- `tool_runs` содержит аргументы, результат и статус.
- Неизвестный скил/битые аргументы не ломают чат.
- Опасные действия не выполняются без подтверждения.
- Тесты с mock-провайдером, без сети; `ruff`, `typecheck`, сборка зелёные.
