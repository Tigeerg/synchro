# API contract — Stage 1 chat hub

> Frozen interface for parallel work. The backend is the source of truth; if code and this
> table disagree, stop and ask the lead before changing either side.
>
> Base path: `/api/v1`. All endpoints except `/health`, `/api/v1/health/db`,
> `/auth/register`, `/auth/login` and `/auth/refresh` require
> `Authorization: Bearer <access_token>`.
>
> Errors use FastAPI's shape: `{"detail": "human-readable message"}` with status 4xx/5xx.
> Validation failures (`422`) return FastAPI's list form in `detail`; the frontend
> normalizes both forms into one message.

## Auth

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/auth/register` | `{email, password, display_name?, locale?}` | `201 {user, tokens}` |
| POST | `/auth/login` | `{email, password}` | `{user, tokens}` |
| POST | `/auth/refresh` | `{refresh_token}` | `Tokens` (flat) |
| POST | `/auth/logout` | — | `204` |
| GET | `/auth/me` | — | `User` |
| PATCH | `/auth/me/preferences` | `{locale: "ru" \| "en"}` | `User` |

```ts
type User = {
  id: string;
  email: string;
  display_name: string;
  locale: "ru" | "en";
  created_at: string;
};
type Tokens = {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
};
```

Registration is allowed only for the first user or when the owner enables it. A second
registration returns `403`.

## Models

`GET /models` → `{ default_model: string; provider: "mock" | "openai_compatible" | "gemini_direct" | "anthropic_direct"; models: Model[] }`

`provider` — вид провайдера, а не название компании. Новые прямые адаптеры добавляют
значения в этот список без изменения остальных полей.

```ts
type Model = { id: string; name: string; provider: string };
```

## Conversations

```ts
type Tag = { id: string; name: string; color: string };
type Conversation = {
  id: string;
  title: string;
  model: string;
  system_prompt: string | null;
  summary: string | null;
  pinned: boolean;
  archived: boolean;
  tags: Tag[];
  message_count: number;
  created_at: string;
  updated_at: string;
};
```

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/conversations` | `q?, pinned?, archived?, tag_id?, model?, limit?, offset?` | `{items: Conversation[], total: number}` |
| POST | `/conversations` | `{title?, model?, system_prompt?}` | `201 Conversation` |
| GET | `/conversations/{id}` | — | `Conversation` |
| PATCH | `/conversations/{id}` | `{title?, model?, system_prompt?, pinned?, archived?}` | `Conversation` |
| DELETE | `/conversations/{id}` | — | `204` |
| PUT | `/conversations/{id}/summary` | `{summary: string \| null}` | `Conversation` |
| PUT | `/conversations/{id}/tags/{tag_id}` | — | `Conversation` |
| DELETE | `/conversations/{id}/tags/{tag_id}` | — | `Conversation` |

`q` searches the title and message text (case-insensitive substring). `archived` defaults
to `false`; pass `archived=true` to see the archive. `pinned=true` filters pinned only.

## Messages and streaming

```ts
type Message = {
  id: string;
  conversation_id: string;
  sequence: number;
  role: "user" | "assistant";
  content: string;
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_rub: number;
  created_at: string;
};
```

`GET /conversations/{id}/messages?before_sequence=&limit=50` →
`{items: Message[], has_more: boolean}` (ascending by `sequence`).

`POST /conversations/{id}/messages/stream` body `{content: string, model?: string}` →
`text/event-stream`. Events:

```
event: meta
data: {"conversation_id":"...","user_message_id":"...","model":"..."}

event: delta
data: {"text":"..."}

event: done
data: {"message_id":"...","model":"...","title":"...","usage":{"input_tokens":0,"output_tokens":0,"cost_rub":0}}

event: error
data: {"code":"provider_error","message":"..."}
```

The server persists the user message before streaming and the assistant message before
`done`. On provider failure the user message remains and `error` is sent.

## Tags

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/tags` | — | `{items: Tag[]}` |
| POST | `/tags` | `{name, color?}` | `201 Tag` |
| PATCH | `/tags/{id}` | `{name?, color?}` | `Tag` |
| DELETE | `/tags/{id}` | — | `204` |

## Search

`GET /search?q=&model=&date_from=&date_to=&limit=50` →
`{items: SearchHit[]}`

```ts
type SearchHit = {
  conversation_id: string;
  conversation_title: string;
  message_id: string;
  role: "user" | "assistant";
  snippet: string;
  created_at: string;
};
```

## Usage

`GET /usage/summary` →
`{input_tokens: number, output_tokens: number, cost_rub: number, messages: number}`

## Device keys

```ts
type Device = {
  id: string;
  name: string;
  key_prefix: string;
  last_used_at: string | null;
  created_at: string;
};
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/devices` | — | `{items: Device[]}` |
| POST | `/devices` | `{name}` | `201 {device: Device, key: string}` |
| DELETE | `/devices/{id}` | — | `204` |

`key` is returned once and is never stored in plaintext.

## Health

| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{status:"ok", version, environment, provider}` |
| GET | `/api/v1/health/db` | `{status:"ok"}` |
