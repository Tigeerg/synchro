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
| GET | `/auth/oauth/providers` | — | `{items: [{provider, enabled}]}` |
| GET | `/auth/oauth/{provider}/start` | `?mode=login\|link` | `{url: string}` |
| GET | `/auth/oauth/{provider}/callback` | `?code=&state=` | `302` to frontend |
| GET | `/auth/oauth/links` | — | `{items: OAuthLink[]}` |
| DELETE | `/auth/oauth/{provider}` | — | `204` |

```ts
type OAuthLink = {
  provider: "yandex" | "mailru" | "google";
  email: string | null;
  display_name: string | null;
  created_at: string;
};
```

OAuth providers are enabled only when both Client ID and Secret are configured. `start`
returns an authorize URL; `mode=login` is public, `mode=link` requires a bearer token.
The callback redirects to the frontend and puts tokens only in the URL fragment. A login
without an existing link never creates a user; a link that belongs to another user returns
`conflict`. See `docs/06-contracts/step-1.1-design.md` for state, PKCE and redirect details.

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

`GET /models?provider_profile_id=<uuid>` → `{ default_model: string; provider: "openai_compatible" | "gemini_direct" | "anthropic_direct"; models: Model[]; auto_routing: boolean }`

Without `provider_profile_id` the server default provider is returned. With an owned profile
id, the profile's models/default model are returned. `auto_routing` is `true` only when
`SYNCHRO_AUTO_ROUTING` is enabled and a valid concrete strong model resolves for that scope
(not `"auto"`, non-empty, inside the scope's allowed models).

## Provider profiles

```ts
type ProviderKind = "openai_compatible" | "gemini_direct" | "anthropic_direct";
type ProviderProfile = {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string | null;
  has_key: boolean;
  api_key_hint: string | null;
  has_proxy?: boolean;
  proxy_url_hint?: string | null;
  models: string[];
  model_providers: Record<string, string>;
  default_model: string;
  prices: Record<string, [number, number]>;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/provider-profiles` | — | `{items: ProviderProfile[]}` |
| POST | `/provider-profiles` | `ProviderProfileInput` | `201 ProviderProfile` |
| GET | `/provider-profiles/{id}` | — | `ProviderProfile` |
| PATCH | `/provider-profiles/{id}` | `Partial<ProviderProfileInput>` | `ProviderProfile` |
| DELETE | `/provider-profiles/{id}` | — | `204` |
| POST | `/provider-profiles/discover-models` | `{base_url?, api_key?, proxy_url?, profile_id?}` | `{models: string[], items: DiscoveredModel[], price_currency?}` |

`POST /provider-profiles/discover-models` calls `{base_url}/models` of an
OpenAI-compatible API and returns model ids for the form. `api_key` may be omitted when
`profile_id` points to an owned profile with a stored key. The key is never returned or
logged. Discovery is available for `openai_compatible` profiles.
`price_currency` is `RUB` for AITunnel (prices come from its RUB catalog) or `USD` for
OpenRouter (converted with `rub_per_usd`); `null`/absent means no automatic price
conversion and no exchange-rate field is needed.

`DiscoveredModel` is
`{id, provider, category, selectable, price_unit, input_price, output_price, price_from, price_to}`.
`category` is the catalog group (`chat`, `images`, `speech`, `transcriptions`, `videos`,
`embeddings`, `rerank`, `decisions`, `moderations`, or `preset`/`other` for unknown ids).
`selectable` is `true` for chat and `preset` models; other catalog groups and unknown
`other` ids are not selectable. `price_unit` is one of `tokens`, `image`,
`second`, `minute`, `characters`, `request`, or `null`. Token prices use `input_price` /
`output_price` in roubles per 1M tokens; other units use `price_from` / `price_to` in the
matching unit. For AITunnel the public RUB catalog
(`https://api.aitunnel.ru/public/aitunnel/models`) is merged in: existing models get their
category, provider and price, and missing chat models are added and priced. Ids that are not
in the catalog are labelled from `owned_by`: `preset` stays `selectable` but unpriced, any
other id becomes `category: "other"` with `selectable: false`. For other providers every
model is a selectable chat model with `price_unit: "tokens"` and `null` prices. Discovery is
best-effort for prices: a failing public catalog still returns the model list.

`DiscoveredModel` also drives the model picker: the form shows all models, lists chat models
first, disables non-chat rows and can sort by price (cheapest or most expensive; models
without a price go last).

`ProviderProfileInput` has `name`, `kind`, optional `base_url`, `api_key`, `prices`,
`enabled`, plus required `models` and `default_model`. The full API key is never returned:
only `has_key` and `api_key_hint`. Omitted `api_key` on PATCH keeps the stored key; a
non-empty value replaces it.

`base_url` is required for `openai_compatible` and must be `http(s)`. Models are unique and
must contain `default_model`. Deleting a profile clears `provider_profile_id` on projects and
conversations; they fall back to the project/global provider.

## Projects

`provider` — вид провайдера, а не название компании. Новые прямые адаптеры добавляют
значения в этот список без изменения остальных полей.

```ts
type Model = { id: string; name: string; provider: string };
```

## Presets and agents

Built-in catalog, read-only in Step 2.1. All endpoints require auth.

```ts
type Preset = {
  key: string;
  name: string;
  description: string;
  default_agent_keys: string[];
  // Example tasks for the "preset roles" catalog page (Idea 2.1).
  sample_tasks: string[];
  // NOTE: the base `instructions` never leaves the server (commercial content).
};
type Agent = {
  key: string;
  name: string;
  description: string;
  model_tier: "reasoning" | "code" | "fast" | "analysis";
  skills: string[];
};
```

| Method | Path | Response |
|---|---|---|
| GET | `/presets` | `{items: Preset[]}` |
| GET | `/agents` | `{items: Agent[]}` |

## Projects

```ts
type Project = {
  id: string;
  name: string;
  description: string | null;
  preset_key: string;
  default_agent_key: string;
  agent_keys: string[];
  provider_profile_id: string | null;
  conversation_count: number;
  created_at: string;
  updated_at: string;
};
type ProjectDetail = Project & {
  preset: Preset;
  agents: Agent[];
  provider: ProviderProfile | null;
};
type ProjectCreate = {
  name: string;
  description?: string | null;
  preset_key: string;
  agent_keys?: string[];
  default_agent_key?: string;
  provider_profile_id?: string | null;
};
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/projects` | — | `{items: Project[]}` |
| POST | `/projects` | `ProjectCreate` | `201 ProjectDetail` |
| GET | `/projects/{id}` | — | `ProjectDetail` |
| PATCH | `/projects/{id}` | `Partial<ProjectCreate>` | `ProjectDetail` |
| DELETE | `/projects/{id}` | — | `204` |

Deleting a project does not delete its conversations: they become ordinary hub chats and
their composed `system_prompt` is cleared.

`conversation_count` counts active (non-archived) project conversations only. Repeating the
current `preset_key` in PATCH is a no-op for the role set. A real preset change without
`agent_keys` resets roles to the new preset defaults, recomposes prompts of all project
conversations and reassigns chats whose role left the project to the default role.

## Project workspace files

```ts
type WorkspaceFile = {
  id: string;
  path: string;
  name: string;
  mime: string;
  size_bytes: number;
  version: number;
  file_group_id: string;
  replaces_id: string | null;
  created_at: string;
  updated_at: string;
};

type WorkspaceFileVersion = {
  id: string;
  version: number;
  size_bytes: number;
  sha256: string;
  mime: string;
  created_at: string;
  is_current: boolean;
};

type WorkspaceFileVersionList = {
  items: WorkspaceFileVersion[];
  total: number;
};

type WorkspaceFileList = {
  items: WorkspaceFile[]; // current versions only
  total: number;
  used_bytes: number; // every version on disk
  limits: {
    max_file_bytes: number;
    max_project_bytes: number;
    max_files: number;
  };
  /** Every folder path (all ancestors), including empty marker-only folders. */
  folders?: string[];
};
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/projects/{id}/files` | — | `WorkspaceFileList` (current versions only) |
| POST | `/projects/{id}/files` | multipart `file`, optional `path` | `201 WorkspaceFile` (same `path`+`sha256` reuses current; occupied path gets `(2)` suffix) |
| GET | `/projects/{id}/files/{file_id}` | — | binary attachment (any version by id) |
| GET | `/projects/{id}/files/{file_id}/sheet` | — | `SheetViewerResponse` (XLSX/CSV, 3.5.1 T1) |
| GET | `/projects/{id}/files/{file_id}/versions` | — | `WorkspaceFileVersionList` (newest first, `is_current`) |
| POST | `/projects/{id}/files/{file_id}/replace` | multipart `file` | `201 WorkspaceFile` new version; `200` current if same `sha256` |
| PATCH | `/projects/{id}/files/{file_id}` | `{ folder?: string \| null; name?: string }` | `WorkspaceFile` |
| DELETE | `/projects/{id}/files/{file_id}` | — | `204` (deletes the whole version group) |
| POST | `/projects/{id}/folders` | `{ folder: string }` | `201 { folder }` |
| PATCH | `/projects/{id}/folders` | `{ old: string; new: string }` | `204` |
| DELETE | `/projects/{id}/folders?folder=` | — | `204` |

File versions (2.7.1 §6.1, 1.96.0): each version is a separate `workspace_files` row with
the same `path`/`name`, increasing `version`, shared `file_group_id` and `replaces_id`
pointing to the previous version. Lists, counts and document search see only the current
(maximum `version`) row; old versions stay downloadable/viewable by their `id` and via
`/versions`. Quotas count all versions on disk in `used_bytes` and current rows for
`max_files`. Explicit replacement is only `POST .../replace`; replacing with the same
hash returns the current row without creating a version. Deleting any id in the group
removes all versions, disk files, attachments and chunks.

### Project workspace (A2, off unless `project_workspace_enabled`)

`GET /projects/{id}/workspace` returns `{enabled}` (always `200`); the other routes return `404`
while the flag is off. All are owner-scoped.

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/projects/{id}/workspace/overview` | — | `{goal, description, now[], next[], needs_decision[], blocked[], stage, total, last_decisions[], last_results[]}` |
| GET | `/projects/{id}/work-items` | `?status=&hold=` | `WorkItem[]` |
| POST | `/projects/{id}/work-items` | `{title, goal?, expected_result?, status?, assignee_kind?, assignee_ref?, reviewer_kind?, reviewer_ref?, position?, dependencies?, materials?}` | `201 WorkItem` |
| GET | `/projects/{id}/work-items/{item_id}` | — | `WorkItemDetail` (item + `events[]`) |
| PATCH | `/projects/{id}/work-items/{item_id}` | partial `WorkItem` | `WorkItem` |
| DELETE | `/projects/{id}/work-items/{item_id}` | — | `204` |
| POST | `/projects/{id}/work-items/{item_id}/accept` | — | `WorkItem` (`accepted`) |
| POST | `/projects/{id}/work-items/{item_id}/request-changes` | `{notes, to_status?}` | `WorkItem` |
| POST | `/projects/{id}/work-items/{item_id}/run` | — | `202 {queue_item_id, run_id, status}` |
| POST | `/projects/{id}/work-items/{item_id}/cancel` | — | `{cancelled}` |
| GET | `/projects/{id}/team` | — | `{members[], human_invites_available}` |
| GET | `/projects/{id}/materials` | — | `{source[], working[], result[], archive[], toc[]}` |
| GET | `/projects/{id}/materials/{file_id}/context` | — | `{file_id, used_in[], replaces[], versions}` |
| PATCH | `/projects/{id}/materials/{file_id}` | `{material_kind: source\|working\|result\|archive}` | `Material` |
| GET | `/projects/{id}/inbox` | `?status=open` | `Suggestion[]` |
| POST | `/projects/{id}/inbox` | `{kind, content, conversation_id?}` | `201 Suggestion` |
| POST | `/projects/{id}/inbox/{sid}/accept` | `{create_item?}` | `Suggestion` |
| DELETE | `/projects/{id}/inbox/{sid}` | — | `204` |

В 1.80.0 `WorkItem` дополнен `priority: low|normal|high|urgent` (по умолчанию
`normal`, поддерживается POST/PATCH) и `conversation_id: UUID|null` (только чтение,
связанный чат запуска). Зависимости должны принадлежать этому проекту и не образовывать
циклы. DELETE используемой предпосылки возвращает 422.

`PUT /projects/{id}/workspace/team/{agent_ref}` принимает частичные
`{project_title?, responsibility?, reports_to?, project_skills?, hands_off_to?, reviews?}`
и возвращает `TeamCardRead`. Участник — ИИ-роль текущего проекта; ссылки — ключ его роли
либо `owner`. Подчинённость ациклична. `GET /projects/{id}/team` возвращает дополнительные
`project_title`, `reports_to`, `project_skills`. Выбор возможностей описательный и не
изменяет доступ к инструментам; чужой проект/участник недоступен.

Work item statuses: `proposed → ready → in_progress → review → accepted`; `hold` is
`none|waiting_user|blocked|error|cancelled`. Completion by the model never yields `accepted` —
only the owner's `accept`. A new chat suggestion never changes the plan until it is accepted.
`run` (A3) queues the assignee + independent reviewer role chain through the single durable
executor: the queue item has `kind=work_item`, links `work_item_id`, and after it finishes the
item moves to `review` (or `hold=error`). `cancel` stops the queued/running item. `run` is
idempotent while a run is active and refuses a second item that would write the same material.

All routes are owner-scoped; a foreign project or file is `404`. `path` is a normalised
relative path with `/` separators, no leading slash, no `..`, no empty segments, at most 500
characters. A duplicate path in one project is `409`. Uploading beyond the per-file or
per-project limit is `413`; an invalid path is `422`. Downloads are always returned as
`Content-Disposition: attachment` with `X-Content-Type-Options: nosniff`, so HTML and SVG
are never rendered inline. See `docs/06-contracts/step-2.7-design.md` for storage and quota details.

Folders are implicit path segments; an empty folder is stored as a hidden `.keep` marker and
never listed as a file. `PATCH .../files/{id}` and `PATCH .../folders` change the stored path
only (the row id stays), so chat attachments that reference the file keep working. Moving a
folder into itself or a descendant is `422`; renaming onto an existing folder/file is `409`.
`DELETE .../folders` removes the folder and everything under it (the UI shows the count and
size first); the same service backs the chat files panel, so both views share one storage.

## Conversation files: folders, move, rename

The chat files panel works on the same rows. For a chat inside a project the paths are the
project paths; for a chat without a project they live under a `chat-<id>/` prefix in the
hidden "Вложения" project. Ownership is checked per conversation, and for a projectless chat
a file must also be attached to that conversation.

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/conversations/{id}/folders` | `{ folder }` | `201 { folder }` |
| PATCH | `/conversations/{id}/folders` | `{ old, new }` | `204` |
| DELETE | `/conversations/{id}/folders?folder=` | — | `204` |
| PATCH | `/conversations/{id}/files/{file_id}` | `{ folder?: string \| null, name?: string }` | `{ path }` |
| DELETE | `/conversations/{id}/files/{file_id}` | — | `204` |
| POST | `/conversations/{id}/files/reorder` | `{ ordered_ids: string[] }` | `204` |

`folder` omitted keeps the current folder (rename); `folder: ""` moves to the root. Creating
a folder that already exists, or renaming onto an existing folder/file, is `409`; moving a
folder into itself is `422`.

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
  project_id: string | null;
  agent_key: string | null;
  project_name: string | null;
  provider_profile_id: string | null;
  preset_key: string | null;
  mode: "standard" | "flow";
  /** Plan/Act (stage 9): plan first, read-only until the plan is approved. */
  plan_mode: boolean;
  /** Second-pass answer critic (stage 10b): check and revise the answer. */
  critic_mode: boolean;
  /** Hidden system chat: excluded from `/conversations`, still reachable by id. */
  hidden: boolean;
  created_at: string;
  updated_at: string;
};
```

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/conversations` | `q?, pinned?, archived?, tag_id?, model?, project_id?, unassigned?, limit?, offset?` | `{items: Conversation[], total: number}` |
| POST | `/conversations` | `{title?, model?, system_prompt?, project_id?, agent_key?, preset_key?, provider_profile_id?, hidden?}` | `201 Conversation` |
| GET | `/conversations/{id}` | — | `Conversation` |
| GET | `/conversations/{id}/usage` | — | `UsageRead` |
| PATCH | `/conversations/{id}` | `{title?, model?, system_prompt?, project_id?, agent_key?, pinned?, archived?, provider_profile_id?, research_mode?, plan_mode?, critic_mode?, hidden?, chat_files?, chat_file_map?}` | `Conversation` |
| GET | `/conversations/{id}/move-preview` | `project_id` | `MovePreview` |
| POST | `/conversations/{id}/turns` | `{content, model?, attachment_ids?}` + header `Idempotency-Key?` | `202 {queue_item_id, run_id, status, queue_position}` |
| GET | `/conversations/{id}/turns` | - | `QueueItemRead[]` |
| POST | `/conversations/{id}/turns/{item_id}/cancel` | - | `{queue_item_id, run_id, status, queue_position}` |
| GET | `/conversations/{id}/active-run` | - | `{run_id, queue_item_id, status, last_seq}` |
| GET | `/agent-runs/config` | - | `{queue_enabled, journal_enabled}` |
| GET | `/agent-runs/{id}` | - | `AgentRunRead` |
| GET | `/agent-runs/{id}/events` | `after?` | `AgentEventRead[]` |
| GET | `/agent-runs/{id}/stream` | header `Last-Event-ID` или `after?` | SSE: `id: <seq>`, `event: <type>`, `data: {...}` |
| POST | `/agent-runs/{id}/cancel` | - | `{run_id, status, cancelled}` |
| GET | `/projects/{id}/permissions` | - | `ToolPermissionRead[]` |
| PUT | `/projects/{id}/permissions` | `{skill_key, resource_pattern?, decision}` | `ToolPermissionRead` |
| DELETE | `/projects/{id}/permissions` | `skill_key`, `resource_pattern?` | `204` |
| GET | `/projects/{id}/hooks` | - | `{hooks: HookSpec[], error: string \| null}` |
| PUT | `/projects/{id}/hooks` | `{hooks: HookSpec[]}` | `{hooks: HookSpec[], error: null}` |
| GET | `/memories` | - | `{items: MemoryRead[]}` |
| POST | `/memories` | `{content, kind?, project_id?}` | `201 MemoryRead` |
| PATCH | `/memories/{id}` | `{content?, kind?}` | `MemoryRead` |
| DELETE | `/memories/{id}` | - | `204` |
| POST | `/conversations/{id}/messages/{message_id}/refine` | `{mode: check\|rewrite}` | `{message_id, changed, content, issues, usage}` |
| GET | `/conversations/{id}/permissions` | - | `ToolPermissionRead[]` |
| PUT | `/conversations/{id}/permissions` | `{skill_key, resource_pattern?, decision, expires_at?}` | `ToolPermissionRead` |
| DELETE | `/conversations/{id}/permissions` | `skill_key`, `resource_pattern?` | `204` |
| DELETE | `/conversations/{id}` | — | `204` |
| PUT | `/conversations/{id}/summary` | `{summary: string \| null}` | `Conversation` |
| PUT | `/conversations/{id}/tags/{tag_id}` | — | `Conversation` |
| DELETE | `/conversations/{id}/tags/{tag_id}` | — | `Conversation` |

`q` searches the title and message text (case-insensitive substring). `archived` defaults
to `false`; pass `archived=true` to see the archive. `pinned=true` filters pinned only.
`unassigned=true` returns only chats without a project; combining it with `project_id` is
`422`.

`hidden=true` marks a **system chat** (e.g. the embedded assistant chat that lives only inside
the Assistant section): it is excluded from the `/conversations` list but remains reachable by
id via `GET /conversations/{id}`. Set it on create or switch it later with `PATCH`.

For a project conversation the server always composes `system_prompt` from the project
preset and role: a client-supplied `system_prompt` is ignored on create and PATCH, and
changing `agent_key` recomposes it.

A **thematic chat** is a normal conversation without a project that supplies `preset_key`
and an optional `agent_key`. The server composes the prompt from the preset and role, ignores
a client `system_prompt`, and defaults the role to the preset's first default agent. An
explicit role must be one of the preset's `default_agent_keys`; other catalog roles are
rejected with `422`. Passing both `project_id` and `preset_key` is `422`; `agent_key`
without a project or preset is `422`.
Thematic chats are listed normally and carry `preset_key` for display. `PATCH` accepts
`agent_key` for project and thematic chats but does not change `preset_key`; changing the
preset of an existing chat is not supported.

`PATCH` also accepts `project_id` to move a chat into a project or `null` to detach it.
Moving applies the project preset + role prompt, chooses the project's default role when
the current one is unavailable, and snapshots the project provider. Detaching clears the
project role, preset, prompt and provider snapshot; the chat becomes standard. A Flow chat
cannot be moved into a project.

`chat_files` and `chat_file_map` choose where a projectless chat's attachments land when it
moves into a project that already has files or folders: `root` (project root), `chat_folder`
(a folder named after the chat) or `sort` with `chat_file_map` mapping each attachment path
(or name) to an existing project folder (`""` = root). Without them the server uses `root`.
The server validates the strategy, that the map covers every attachment and that every target
folder exists in the project; otherwise the move is rejected with `422` and nothing changes.
The fields are ignored when `project_id` is absent. Ignored for a chat that already belongs
to a project — its files stay in the previous project. The hidden system project
("Вложения") is rejected with `422` as a move target.

`GET /conversations/{id}/move-preview?project_id=…` returns `MovePreview`
`{chat_files: string[], project_has_files: boolean, project_folders: string[]}` so the move
dialog knows whether it must ask about files. `chat_files` lists only the files the server
would really move (the chat's attachments in the hidden "Вложения" project); a chat that
already belongs to a project returns an empty list. The endpoint is owner-scoped and rejects
the hidden system project with `422`.

`POST /conversations/{id}/turns` is the durable counterpart of the streaming endpoint
(Stage 2.1, disabled unless `SYNCHRO_AGENT_MESSAGE_QUEUE_ENABLED` is on and the execution
journal is enabled): it accepts `{content, model?, attachment_ids?}` and returns `202` with
`{queue_item_id, run_id, status, queue_position}` immediately. A repeated request with the
same `Idempotency-Key` header returns the same queue item instead of creating a second task;
a background executor runs the turn independent of the HTTP connection. `GET
/conversations/{id}/turns` lists the queue (owner-scoped, `QueueItemRead[]`), and `POST
/conversations/{id}/turns/{item_id}/cancel` cancels durably. The queue binds exactly the
`attachment_ids` of the turn to its user message (or every still-unbound attachment when the
list is empty), supports Flow chats, and runs the post-reply hooks (rolling summary, Flow
compression, title) after a successful turn; with the flag off the new routes return `404`.

`GET /agent-runs/{id}` returns the run state (owner-scoped), `GET /agent-runs/{id}/events?after=seq`
returns ordered events after a sequence number, and `GET /agent-runs/{id}/stream` is an SSE
projection: it first replays durable events after `Last-Event-ID` (or `after`) and then follows
live updates. The database is the source of truth, so a client that lost a live event catches
up by re-reading events after its last `seq` instead of keeping a wrong status.

`GET|PUT|DELETE /projects/{id}/permissions` and `GET|PUT|DELETE /conversations/{id}/permissions`
manage project- and conversation-scoped tool permissions (owner-scoped): a
`{skill_key, resource_pattern}` pair maps to `allow|ask|deny`; the most specific active
pattern wins, and `DELETE` revokes (the row is kept for audit; conversation revoke is
idempotent `204`). `ToolPermissionRead` includes optional `expires_at`; expired and revoked
conversation rules are ignored and omitted from the active list. Skill keys must exist in
the catalog (`422` otherwise). The server evaluates the policy before a tool runs:
`critical` → deny, then project rule → conversation rule → `auto_approve_skills` → catalog
(`safe` → allow, `confirm` → ask, `critical` → deny); deny from any rule level wins, and a
conversation `allow` cannot widen `critical`. `auto_approve_skills` (`SYNCHRO_AUTO_APPROVE_SKILLS`)
defaults to routine workspace/tracker actions (`run_python`, `write_file`, `edit_file`,
`apply_diff`, `doc_edit`, `spreadsheet_edit`, `update_task`, `complete_task`, `update_event`,
`update_note`); destructive, external (SSH/git), paid and config-changing tools remain
confirm-gated unless explicitly allowed by a rule. A model-supplied `confirm: true` is not
consent.

`GET|PUT /projects/{id}/hooks` manages project hooks stored in `.synchro/hooks.json`
(owner-scoped, `2.7.21`). `HookSpec` is `{name?, event: pre_tool|post_tool|stop,
matcher?: string|string[], command: string[], timeout_seconds?: number,
on_failure?: block|warn}`; `command` must pass the sandbox allowlist (`pytest`,
`python -m compileall -q .`, `npm test`, `npm run build`, `git`), `matcher`
supports skill keys/globs, and `post_tool` accepts only `warn` (`422` otherwise).
`GET` returns the canonical list plus `error` when the stored file is malformed;
`PUT` validates and writes a new file version (old versions remain).

`GET/POST/PATCH/DELETE /memories` manage durable memories (`2.7.26`, owner-scoped):
`MemoryRead = {id, content, kind: fact|preference|decision, project_id, source,
created_at, updated_at}`. Secrets/passwords/tokens and duplicates return `422`;
`project_id` must belong to the user. Memory is injected into chat context as a
bounded system block (global + current project); background auto-extraction runs
only for durable-cue messages after standard chats.

`POST /conversations/{id}/messages/{message_id}/refine` (`2.7.27`) runs an
explicit user action on a finished assistant message: `mode=check` reviews with
the critic and applies a valid revision, `mode=rewrite` asks for a clearer
rewording preserving facts/constraints. The route is owner-scoped, returns
`{message_id, changed, content, issues, usage}`, updates content/parts and adds
the call's usage to the message and aux ledger; invalid revisions are rejected
with an explanatory issue without changing the message.

`plan_mode` (Plan/Act, stage 9) toggles the chat's «plan first» mode via `PATCH`. While
`true` the server adds `PLAN_MODE_INSTRUCTION` to the system context and blocks every tool
outside the read-only whitelist plus `update_plan` before confirmation/permission checks,
returning a normal error tool result (persisted in `tool_runs`, no `PendingTool`, no side
effects). The client approves by `PATCH {plan_mode: false}` followed by a regular message
«План утверждён — выполняй»; the server never disables the mode automatically.

`critic_mode` (answer critic, stage 10b, default `false`) toggles the per-chat second-pass
review. When `true`, after a non-branch meaningful answer the server calls the critic model
(`SYNCHRO_CRITIC_MODEL`, or the answering model when empty) with the user's question and the
finished answer. The critic returns strict JSON `{verdict: "ok"|"issues", issues: [...],
revised_answer: "..."}`; only `issues` with a non-empty changed `revised_answer` replaces the
answer. Critic token/cost usage is added to the turn's `Message`, `done.usage`, journal and
accounting; failures are fail-open (original answer kept, no `error` event). The stored
assistant `Message.model` remains the answering model. Branches, pending-confirmation
placeholders, empty/error turns and generated-file-only stubs are not critiqued.

`provider_profile_id` selects the API provider of a standalone chat. It is only valid
without `project_id`: a project chat always takes the project provider and the combination
is `422`. On create the profile must be owned and enabled, otherwise `422`. On `PATCH` a
non-project chat can switch to another owned, enabled profile or pass `null` to return to
the global server provider; a project chat rejects `provider_profile_id` with `422`.
Switching the provider resets `model` to the new profile's default when the current model is
not part of that profile. A project change in the same request re-derives the provider and
ignores `provider_profile_id`.

`model: "auto"` (routing option, stage 9b): on `POST /conversations` and `PATCH
/conversations/{id}` the literal `"auto"` is accepted without regular model validation only
when `auto_model_allowed` is true for the resolved scope (routing enabled and a valid strong
model resolves). The value is stored on the conversation as `"auto"`; every turn is routed
fresh, while the assistant `Message.model`, stream `meta`/`done` and escalation reflect the
actual concrete model. With routing disabled, `"auto"` is rejected like any unavailable model
(or falls back to the scope default on provider/project changes). A branch of an `"auto"`
conversation resolves one concrete model through routing for the provider (no cheap→strong
escalation in branches); the conversation keeps `"auto"`. The UI shows the «Авто — по
сложности задачи» option only when `GET /models` reports `auto_routing: true`.

Secrets guard: `POST /secrets/scan` body `{content: string}` returns
`{findings: [{kind, label, start, end, masked, hints: {host?, port?, username?}}]}`
without echoing the raw secret. Chat inputs (`/messages/stream`, `/turns`, branch
stream/turns) additionally mask detected secrets server-side before saving or sending
to the model (`[секрет скрыт]`). The UI may save an SSH credential into the encrypted
`server_connections` keyring first and send `[SSH-профиль: name]`.

Agent tuning (explicit, rollbackable): `GET /agent/tuning` returns active items and
stock notes; `POST /agent/tuning/analyze {kind: "answer"|"skills"}` analyzes the user's
recent masked traces and returns a proposal without applying it; `POST
/agent/tuning/apply {kind, instructions, summary?}` activates the instructions for
the user's chats; `DELETE /agent/tuning/{kind}` restores stock behaviour. Per-turn
economy limits: `agent_turn_max_tokens` (400 000 since 2.5.0; the budget counts
cumulative input+output across tool rounds), `agent_turn_max_cost_rub`,
`agent_max_tool_calls_per_turn`, `agent_max_subagents_per_turn`; exceeding them stops
the turn/tool (`budget_exhausted` or a tool error) and is accompanied by the system
economy instruction. When the budget or tool-round limit is reached mid-investigation,
the server makes one final tool-free completion over the collected data (2.5.0); if
that completion is empty it appends an explicit «Ответ не завершён… напишите
„продолжи“» notice instead of ending silently with an interim progress note
(BR-0033/0034). The effective per-turn limit is never shown as a bare progress-only
assistant message.

Post-benchmark improvements (2.7.0): `fetch_url` accepts `urls` (1–5 addresses)
in addition to `url` and fetches them concurrently, returning `{results: [...]}` with
per-URL errors (`url` keeps the legacy single-page payload); `web_search` is not
required when an explicit domain is present. `web_search_timeout_seconds` defaults
to 12 s. `spreadsheet_edit` expects all operations (data, formulas, styles,
widths, sheet rename) in one call; when a new version is attached, older unbound
attachments of the same file group are removed (`supersede_unbound_version_attachments`)
so the chat shows one current file. Answer quality rules forbid meta-commentary after
the result. The web client renders `$...$`/`$$...$$` math via `remark-math` +
`rehype-katex`. Eval harness: `scripts/eval/tasks.json` + `evaluate.py` (deterministic
outcome and trajectory checks) — see `scripts/eval/README.md`.

Repetition guard (2.7.2): the SSE stream may emit an extra `replace` event when a
provider starts repeating an answer or reasoning phrase; the server closes the
provider stream, clears the partial loop (keeping only the clean prefix) and retries
once with a no-repetition instruction. If the model loops again without any usable
answer, the stream ends with `error` code `degenerate_repetition` instead of flooding
the chat. The stored assistant message contains only the cleaned final text.

Tool payload scoping (2.6.0): the provider receives a compact subset of resolved
tools — core skills plus groups triggered by the last user messages (files/code,
office/spreadsheet, web, ssh/server, presets, chat/project admin, diagrams/images)
and role skills; all resolved tools stay executable server-side. Descriptions and
schema descriptions are shortened for the provider only. `fetch_url` is resolved
alongside `web_search`/`research`/`browser_read` when web search is ready and is the
preferred path for known URLs; its network errors surface as a clear `SkillError`.
`set_chat_preset` accepts exact keys, Russian preset names and aliases;
`spreadsheet_edit` resolves a guessed sheet name on single-sheet workbooks
(including rename in the same call); `_find_chat_file` matches case/slash variants
and lists available files in the not-found error.

Progressive disclosure for user skills (2.3.0): `UserSkill` accepts/returns
`resources: {path: text}` with paths under `references/`, `scripts/` or `assets/`
(≤20 files, ≤100 KB each; traversal rejected). The skill overlay lists the available
paths only; the safe tool `read_skill_resource {skill, path}` returns the requested
file (≤12 000 chars) on demand. `ui_interaction_design {task?}` returns the UI/animation
interaction checklist and is available in every chat alongside `update_plan`,
`run_subagent` and `read_skill_resource`.

Skill eval (2.4.0): `POST /user-skills/{skill_id}/eval` accepts
`{cases: [{prompt, expect?, avoid?}], instruction_body?, resources?}` (1–10 cases,
optional draft overrides used only for the run) and returns `{skill_id, used_draft,
cases: [{prompt, expect, avoid, with_skill, without_skill}], metrics}`. Each case is
answered by the model with the skill and as a plain baseline; a variant passes when all
`expect` phrases appear (case-insensitive) and no `avoid` phrases do. Metrics include
pass counts/rates, `delta`, token totals and `cost_rub`; usage is metered as
`skill_eval` in the auxiliary ledger. The stored skill body/resources are unchanged by
calling eval; applying a draft is an explicit `PATCH /user-skills/{id}`.

`doc_generate` (2.4.0) re-opens generated DOCX/XLSX/PDF bytes before storing the
attachment and rejects corrupt/empty files with `SkillError`; XLSX text cells that start
with `=` are stored as literal strings (`data_type="s"`) and control characters are
stripped.

`GET /conversations/{id}/usage` returns `UsageRead`
`{input_tokens, output_tokens, cost_rub, messages}` for one chat, including its memory-summary
tokens. It is owner-scoped: a foreign or missing chat returns `404`. A chat without messages
returns zeros.

## Messages and streaming

```ts
type MessageStep = {
  id: string;
  skill: string;
  status: "running" | "ok" | "error" | "pending";
  summary?: string | null;
  detail?: string | null;
};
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
  /** Persisted tool steps (assistant messages only). */
  steps?: MessageStep[];
  /** Ordered parts: text blocks and tool steps in chronological order. */
  parts?: MessagePart[];
};
type MessagePart =
  | { type: "text"; text: string }
  | { type: "reasoning"; text: string }
  | {
      type: "tool";
      tool_run_id: string;
      skill: string;
      status: "running" | "ok" | "error" | "pending";
      summary?: string | null;
      detail?: string | null;
      /** Short safe action hint: query, page host, file path… */
      action?: string | null;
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

event: replace
data: {"text":"..."}

event: reasoning
data: {"text":"..."}

event: tool
data: {"phase":"start","skill":"search_history","status":"running","call_id":"call_1","action":"query"}

event: tool
data: {"phase":"done","skill":"search_history","status":"ok","call_id":"call_1","summary":"найдено 3","action":"query"}

event: done
data: {"message_id":"...","model":"...","title":"...","usage":{"input_tokens":0,"output_tokens":0,"cost_rub":0}}

event: error
data: {"code":"provider_error","message":"..."}
```

The server persists the user message before streaming and the assistant message before
`done`. On provider failure the user message remains and `error` is sent. Intermediate
assistant/tool turns are not stored as raw `messages`, but the final assistant message keeps
ordered `parts` (text blocks, per-round `reasoning` blocks and tool steps with a short
safe `action` hint) and a `steps` projection for clients; they are restored after reload.
Tool events include `call_id` so repeated calls of the same skill stay separate steps;
`detail` (e.g. sandbox output) and `action` are carried live as well. Reasoning parts are
rendered inside the collapsed progress panel, not as a separate page-level block.
`web_search` on a Firecrawl failure/429 transparently falls back to SearXNG, then
Wikipedia; `web_search_max_results` defaults to 8 and snippets keep up to 1500 chars.
SearXNG/fallback results append readable excerpts of the top `web_search_enrich_pages`
pages (default 3, `web_search_enrich_chars` 900) to `snippet`. `run_subagent` runs an isolated role (`task`, optional
`role`, default `researcher`) with only the task prompt, no messages appended to the current
chat, aux usage kind `subagent`, and returns `{role, text, truncated, usage}` (text ≤ 8000
chars). `update_plan` is available in every chat. Interim progress notes written by the
model between tool steps are streamed as `delta`, separated by a blank line, and kept in the
same final assistant message, so the streamed text and the saved history are identical. A
turn may use up to `max_tool_rounds` tool rounds (default 200; research chats
`research_max_tool_rounds`, default 250). On long loops the server prunes older tool outputs
(keeping the latest full results and `tool-output/...` paths) and proactively compacts the
saved history near the context threshold, preserving the current turn's dynamic steps. After
each tool result the server asks the model for a short step report; if the round budget is
exhausted while tool calls are still being requested, one final tool-free completion
produces the answer from the collected information (error code `tool_rounds_exhausted` only
if that also fails). Tool failures never abort the stream; the model receives the error
text.
`replace` (stage 10b) is sent when the finished text is revised before `done` (the answer
critic's corrected answer, or the final file list appended after the last delta / for a
file-only reply); old clients that ignore unknown SSE events simply keep the streamed text,
while the persisted assistant message and `done.usage` include the corrected answer and the
critic's extra usage.

`POST /conversations/{id}/classify-message` body `{message: string, current_task?: string}` →
`{intent: "continue"|"branch", branch_title: string|null, confidence: number}` — пока идёт
исполнение, решает, продолжение это (очередь) или новая задача (ветка). Безопасный фолбэк —
`continue` (любая ошибка/таймаут классификатора). При `confidence < 0.6` клиент показывает
пользователю выбор «в очередь / в отдельную ветку» (3.3 B3) вместо автоматического решения.

`POST /conversations/{id}/subagents/stream` body `{task: string, role?: string,
parent_message_id?: uuid}` → SSE. Одна роль исполняется как субагент в **отдельной ветке**
(свои сообщения под `branch_id`, основная нить не меняется). События `meta {branch_id}`,
`role_start`, `delta`, `role_done`, `error`, `done {text,message_id}`.

`POST /conversations/{id}/chain/stream` body `{task: string, roles?: string[]}` →
`text/event-stream` — цепочка ролей (Куратор → Исполнитель → Ревьюер). Каждая роль получает
**изолированный контекст** (только задача + результат предыдущей роли) и свою модель
(`agent_models` проекта). Роль может вызывать безопасные серверные инструменты
(`web_search`, `fetch_url`, `get_current_time`, `list_*`, `search_history` и т.п.) в коротком
tool-loop (до 3 раундов). События: `role_start {role,index,total}`,
`delta {role,index,total,text}`, `role_done {…}`, `error {role,error}`,
`done {text,total,message_id}`. Задача и итог сохраняются как сообщения чата (учёт токенов и
стоимости идёт в общие итоги). Роли по умолчанию — `agent_keys` проекта или
`curator`/`documentalist`/`reviewer`.

## Git проекта (хаб) и GitHub (опция)

| Метод | Путь | Тело | Ответ |
|---|---|---|---|
| GET | `/projects/{id}/git/status` | — | `{status, files, written, skipped, initialized}` |
| GET | `/projects/{id}/git/log` | `limit?` | `{items: [{sha, author, date, subject}]}` |
| POST | `/projects/{id}/git/commit` | `{message}` | `{status, committed, output}` |
| GET | `/projects/{id}/git/remote` | — | `{connected, url, provider}` (без токена) |
| PUT | `/projects/{id}/git/remote` | `{url, token}` | `{connected, url, provider}` |
| DELETE | `/projects/{id}/git/remote` | — | `{connected:false}` |
| POST | `/projects/{id}/git/push` | `{message?}` | `{status, output}` |

Git-зеркало проекта материализуется из логического дерева файлов. GitHub-remote — **опция**:
только `https://github.com/...`, токен шифруется и не возвращается; push передаёт токен
через env-конфиг git (не в argv). Без подключённого remote push отвечает ошибкой.

## Задачи и заметки (Этап 4.5.2)

Задачи:

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/tasks` | `status, category, due_from, due_to, q, list_id, label` |
| POST | `/tasks/quick-add` | `{text}` — разбор `#метка`, `!p1`, `@Список`, «завтра/сегодня/послезавтра», `HH:MM` |
| GET | `/tasks/today`, `/tasks/upcoming?days=`, `/tasks/inbox` | выборки (открытые) |
| POST | `/tasks/{id}/subtasks` | `{title}` — подзадача (1 уровень) |

Заметки (Keep): `kind` (`text|checklist`), `color`, `pinned`, `archived`, `checklist`
(`[{id,text,done}]`), `reminder_at`; `GET /notes?archived=&trashed=`, `DELETE /notes/{id}`
мягко (корзина), `DELETE ?hard=true` — навсегда, `POST /notes/{id}/restore`.

## Ветки диалога

| Метод | Путь | Тело | Ответ |
|---|---|---|---|
| GET | `/conversations/{id}/branches` | — | `{items: BranchRead[]}` |
| POST | `/conversations/{id}/branches` | `{parent_message_id}` | `201 BranchRead` |
| DELETE | `/branches/{bid}` | — | `204` |
| GET | `/branches/{bid}/messages` | — | `{items: Message[]}` |
| POST | `/branches/{bid}/messages/stream` | `{content, model?}` | SSE (как у чата) |
| POST | `/branches/{bid}/turns` | `{content, model?, attachment_ids?}` + header `Idempotency-Key?` | `202 {queue_item_id, run_id, status, queue_position}` |
| POST | `/branches/{bid}/merge` | `{content}` | `Message` |
| POST | `/branches/{bid}/cancel` | — | `204` |

`BranchRead` включает `run_status` (`idle|running|done|failed`), `started_at`/`finished_at`
(3.3 B2): стрим ветки помечает её `running`, по завершении — `done`/`failed`. `cancel`
честно снимает «в работе» (клиент рвёт свой SSE).

## Вложения чата и чекпоинты

| Метод | Путь | Тело/параметры | Ответ |
|---|---|---|---|
| GET | `/conversations/{id}/attachments` | — | `{items: AttachmentRead[]}` |
| POST | `/conversations/{id}/attachments` | `{file_id}` | `201 AttachmentRead` |
| POST | `/conversations/{id}/attachments/upload` | multipart `file` | `201 AttachmentRead` |
| POST | `/conversations/{id}/attachments/{aid}/retry-extract` | — | `AttachmentRead` (re-schedules background extraction for a failed/pending file) |
| DELETE | `/conversations/{id}/attachments/{aid}` | — | `204` |
| GET | `/conversations/{id}/attachments/versions` | — | `{items: FileVersion[]}` |
| POST | `/conversations/{id}/attachments/versions/{vid}/restore` | — | `201 AttachmentRead` |
| GET | `/conversations/{id}/attachments/{aid}/export` | `format=png\|pdf`, `scale` | attachment (PNG/PDF) |
| GET | `/conversations/{id}/attachments/{aid}/sheet` | — | `SheetViewerResponse` (XLSX/CSV, 3.5.1 T1) |

Загрузка вложения возвращает ответ сразу после сохранения файла: извлечение текста,
конспект и индексация идут в фоне (`schedule_file_extraction`), без удержания
DB-соединения на время парсера/LLM. При длительной подготовке файл остаётся `pending` и
подхватывается сверкой (`reconcile_stuck_extractions`, включая зависшие `extracting`);
`retry-extract` повторно запускает подготовку.

`.../sheet` (Step 3.5.1 T1) — структурированный read-only просмотр таблицы для `.xlsx`
(openpyxl) и `.csv`. Ответ: `{filename, format, truncated, sheets: [{name, rows, cols,
column_widths, merged_ranges, comments, cells: [{address, row, col, value, formula, type,
bold, italic, align, number_format}], truncated}]}`; формулы отдаются текстом и не
вычисляются; лимиты — файл 10 МБ, 20 листов, 500 строк, 100 колонок, 20 000 ячеек
(`truncated: true` при превышении). Ошибки: `404` (чужое вложение/файл), `422`
(не таблица / `.xlsm`/`.xlsb` / ошибка разбора), `413` (файл больше лимита); rate limit
как у `/text`. Разбор идёт в изолированном подпроцессе без сети. Аналогичный эндпоинт
для файлов проекта — `GET /projects/{id}/files/{file_id}/sheet`. Подробности —
`docs/06-contracts/step-3.5.1-tables-design.md`.

`.../export` (Step 2.6.9 / BUG-022) — серверный рендер SVG-схемы владения
(просмотрщик) в PNG/PDF. Источник — каноническая модель диаграммы, если она
есть, иначе сохранённый blob; внешние ресурсы не запрашиваются. Результат
кэшируется по `sha256(SVG+format+scale)` в скрытый TTL-кэш (24 ч, не в
workspace, не в квотах), дедуплицируется; `scale` по умолчанию 2.0. Ошибки:
`401/403` (нет доступа), `404` (нет вложения), `422` (не SVG), `413` (SVG
слишком большой), `503` (серверный рендерер недоступен).

`FileVersion` — снапшот сгенерированного файла (чекпоинт): `{id, name, path, mime,
size_bytes, reason, created_at}`. При пересоздании файла с тем же именем прежняя версия
сохраняется (до 30 на чат), её можно восстановить как новое вложение.

## Skills and tool runs

```ts
type Skill = {
  key: string;
  name: string;
  description: string;
  danger: "safe" | "confirm" | "critical";
  input_schema: Record<string, unknown>;
};
type ToolRun = {
  id: string;
  skill_key: string;
  arguments: Record<string, unknown>;
  result: string | null;
  summary: string | null;
  detail: string | null;
  status: "ok" | "error" | "pending";
  error: string | null;
  created_at: string;
  completed_at: string | null;
};
type PendingToolAction = {
  id: string;
  skill_key: string;
  summary: string;
  arguments: Record<string, unknown>;
  status: "pending" | "executing" | "approved" | "rejected" | "failed" | "unknown";
  result: string | null;
  detail: string | null;
  created_at: string;
  started_at: string | null;
  resolved_at: string | null;
  already_resolved: boolean;
  conflict: boolean;
};
```

| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/skills` | — | `{items: Skill[]}` |
| GET | `/conversations/{id}/tool-runs` | `limit?, offset?` | `{items: ToolRun[], total: number}` |
| GET | `/conversations/{id}/pending-tools` | `status?, limit?` | `{items: PendingToolAction[]}` |
| GET | `/conversations/{id}/pending-tools/{pid}` | — | `PendingToolAction` |
| POST | `/conversations/{id}/pending-tools/{pid}/resolve` | body `{approve: boolean, arguments?, remember?: "project" \| "conversation" \| "turn"}` | `PendingToolAction` (or `202` while executing) |

Skills are enabled per agent role. `safe` skills run immediately. A `confirm` skill in the
default auto-approve list (`run_python`, `write_file`, `edit_file`, `apply_diff`, `doc_edit`,
`spreadsheet_edit` и обновление задач/событий/заметок) тоже выполняется без диалога; явное
правило чата/проекта `ask`/`deny` это переопределяет. Остальные `confirm` skills do
not execute from the model's arguments: the server records a `PendingTool`, streams
`pending_tool_id`, and waits for the user. The list/get endpoints restore pending dialogs
after a reload and expose stored results; they are owner/conversation scoped. Resolve is
idempotent: the first request claims the row atomically and executes it, a repeated request
returns the stored status/result with `already_resolved=true` and never executes twice, a
conflicting decision returns `conflict=true`, and a fresh `executing` action returns `202`
for polling. Changed arguments are rejected with `409`. A `confirm: true` value inside the
model's tool arguments is ignored and is not consent. With `approve=true` and
`remember="project"` the server stores a project `allow` rule for the skill (the chat must
belong to a project, else `422`); `remember="conversation"` stores a chat-level `allow` rule
(works for thematic chats, the hidden assistant chat and project chats) with `expires_at`
empty; `remember="turn"` stores the same chat-level `allow` rule with
`expires_at = now + confirm_temp_allow_minutes` (`SYNCHRO_CONFIRM_TEMP_ALLOW_MINUTES`,
default 30, 1..240): the skill is silently allowed in that chat until expiry and asks
again afterwards. The rule is written only by the single winning claim and only on
approval, so a rejected, repeated or conflicting resolve never duplicates or creates it;
the next call of the same skill is evaluated as `allow`. The confirmation card shows
readable argument rows (`chat.toolArg*`) with raw JSON under `chat.toolConfirmDetails`
and offers «Разрешить в этом ходе» (`chat.toolConfirmAllowTurn`, with the TTL hint) next to
the project/chat remember buttons. `critical` skills are not executed in the normal tool
loop. An `executing` action older than `pending_tool_stale_seconds` becomes
`unknown`; it is not retried automatically. Tool runs are scoped to the current user, newest
first; a foreign conversation is `404`.

## Flow mode

```ts
type ConversationMode = "standard" | "flow";
type FlowNote = {
  id: string;
  content: string;
  created_at: string;
  updated_at: string;
};
type PromoteRequest = { project_id: string; agent_key?: string };
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/flow` | — | `Conversation` (creates or returns the single flow chat) |
| POST | `/flow/reset` | — | `Conversation` |
| GET | `/conversations/{id}/flow-notes` | — | `{items: FlowNote[]}` |
| DELETE | `/flow-notes/{id}` | — | `204` |
| POST | `/conversations/{id}/promote` | `PromoteRequest` | `201 Conversation` |

`Conversation.mode` is `standard` or `flow`. `/conversations` excludes flow chats by default;
they remain available by direct id. Only the last 12 messages are kept; older messages are
compressed into `flow_notes` and deleted after a successful extraction. `promote` copies a
compact summary of the last meaningful exchange into a normal project conversation and leaves
the flow chat untouched.

## Automations (Stage 7, off unless `automation_enabled` + durable queue)

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/automations` | `?conversation_id?` | `ScheduledPrompt[]` |
| GET | `/conversations/{id}/automations` | — | `ScheduledPrompt[]` |
| POST | `/conversations/{id}/automations` | `{title, content, run_at, interval_seconds?, model?}` | `201 ScheduledPrompt` |
| PATCH | `/automations/{id}` | `{title?, content?, run_at?, interval_seconds?, clear_interval?, enabled?}` | `ScheduledPrompt` |
| DELETE | `/automations/{id}` | — | `204` |

`run_at` is ISO 8601 with an offset. A due prompt is enqueued as a normal durable turn
(`Idempotency-Key = auto-<id>-<epoch>`), so it runs even with no browser open; one-shot
prompts disable themselves after firing, repeating ones advance `next_run_at`. All routes are
owner-scoped and return `404` when automations are disabled.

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

## Client-side search bridge (2.9.0)

When the server-side search chain (`Firecrawl → SearXNG → Wikipedia`) fails or
returns no results, `run_web_search_for_user` may ask a connected client of the
same user to search from the user's IP (keyless Parallel/Exa MCP). The client
long-polls for tasks and posts normalized results back:

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/client-search/claim` | `{wait_seconds?: 0..3}` (default 1.5) | `{task: {id, query, limit} \| null}` |
| POST | `/client-search/{request_id}/result` | `{results: [{title?, url, snippet?}], error?: string}` | `{accepted: true}` or 404 |

Both endpoints require auth (owner-scoped for the user); tasks are user-scoped,
bounded (≤10 results, URL must be http/https, snippet ≤1500 chars) and expire
after `client_search_timeout_seconds` (default 15 s) if no result arrives. If no
client is polling, the request returns `null` immediately and the original
server error is preserved. `SYNCHRO_CLIENT_SEARCH_ENABLED=false` disables the
bridge. The web client runs 3 background workers only while a reply streams and
calls Exa (`mcp.exa.ai/mcp`) then Parallel (`search.parallel.ai/mcp`) directly;
the production CSP allows `connect-src 'self' https://mcp.exa.ai
https://search.parallel.ai`.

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

## SSH-соединения (Этап 3.7, S1)

Профили SSH-серверов владельца. Секреты (ключ/пароль) подаются только на вход,
хранятся Fernet-шифром (как ключи провайдеров, 2.4) и **никогда** не возвращаются
API: наружу — только `has_auth` и подсказка `auth_hint` (первые/последние символы).
Чужой профиль и несуществующий возвращают одинаковый `404`.

```ts
type ServerConnection = {
  id: string;
  name: string;
  host: string;
  port: number;
  username: string;
  auth_kind: 'key' | 'password';
  has_auth: boolean;
  auth_hint: string | null;
  note: string | null;
  created_at: string;
  updated_at: string;
};
```

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/server-connections` | — | `{items: ServerConnection[]}` |
| POST | `/server-connections` | `{name, host, port?, username, auth_kind, key?/password?, passphrase?, note?}` | `201 ServerConnection` |
| GET | `/server-connections/{id}` | — | `ServerConnection` |
| PATCH | `/server-connections/{id}` | частичное обновление (смена секрета — новая подача) | `ServerConnection` |
| DELETE | `/server-connections/{id}` | — | `204` |
| POST | `/server-connections/{id}/test` | — | `{ok, detail}` — `echo ok`-проба для проверки профиля |

Скиллы (в каждом чате): `ssh_list` (safe), `ssh_run` / `ssh_write_file` (SFTP) /
`ssh_daemon` (nohup или systemd-юнит) — все `confirm`, таймаут ≤ 120 с, лимит вывода
64 КБ, секреты в выводе маскируются; опасные паттерны (reboot, rm -rf,
systemctl stop, ufw/iptables, docker rm -f) подсвечиваются карточкой подтверждения
как критичные. Журнал — `tool_runs`. Профили создаются в UI «Настройки → Серверы»,
не в чате (секреты в чат не пишем).

## Health

| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{status:"ok", version, environment, provider, provider_source}` |
| GET | `/api/v1/health/db` | `{status:"ok"}` |

## Возможности (Этап 3.1, Э5)

| Method | Path | Response |
|---|---|---|
| GET | `/capabilities` | `{items: [{id, title, description, executors, status, reason?}]}` |

Статус возможности (`status`) учитывает доступные исполнители: `server` — всегда, `cloud` —
по ключу платформы, `device` — если подключено устройство с этой возможностью. Каталог —
`backend/app/capabilities/catalog.yaml` (`code.compile`, `speech.stt/tts`, `mcp.run`,
`webapp.*`, `skill.run` и др.).

## Личный ассистент (Этап 4.5, Э0)

Все эндпоинты требуют вход и скоупятся по `user_id`; чужая запись — `404`.

| Method | Path | Body / Query | Response |
|---|---|---|---|
| GET | `/tasks?status=&category=&due_from=&due_to=&q=&limit=&offset=` | — | `{items: Task[], total}` |
| POST | `/tasks` | `{title, description?, priority?, due_at?, due_window?, due_note?, category?, goal_id?, event_id?}` | `201 Task` |
| GET | `/tasks/{id}` | — | `Task` |
| PATCH | `/tasks/{id}` | partial | `Task` |
| DELETE | `/tasks/{id}` | — | `204` |
| POST | `/tasks/{id}/complete` | — | `Task` |
| GET | `/goals?status=&horizon=` | — | `{items: Goal[]}` |
| POST | `/goals` | `{title, description?, horizon?, status?}` | `201 Goal` |
| PATCH | `/goals/{id}` | partial | `Goal` |
| DELETE | `/goals/{id}` | — | `204` |
| GET | `/events?from=&to=` | — | `{items: Event[]}` |
| POST | `/events` | `{title, starts_at, ends_at?, all_day?, location?, note?, reminder_minutes?}` | `201 Event` |
| PATCH | `/events/{id}` | partial | `Event` |
| DELETE | `/events/{id}` | — | `204` |
| GET | `/notes?q=&tag=` | — | `{items: Note[]}` |
| POST | `/notes` | `{title?, body, tags?}` | `201 Note` |
| PATCH | `/notes/{id}` | partial | `Note` |
| DELETE | `/notes/{id}` | — | `204` |
| GET | `/agenda/today` | — | `{date, tasks_today, tasks_overdue, events_today}` |

Скилы роли «Секретарь» включают `extract_promises` — детектор обещаний в тексте
(«созвонимся в среду», «пришлю завтра»): возвращает фрагменты с типом `task`/`event` и датой,
а создание дела/события идёт отдельно через `create_task`/`create_event` (confirm).

## Обращения о проблемах (Этап 2.11.1)

Автор видит только свои обращения, владелец — все. Артефакты (`report.md`, `context.json`,
`logs.txt`, `screenshots/`) пишутся на диск в `bug_reports_dir/<BR-…>`, **не в git**;
логи маскируются, скриншоты пересохраняются без EXIF. Хранение — 30 дней.

| Method | Path | Body / Query | Response |
|---|---|---|---|
| POST | `/bug-reports` | `{title, description, steps?, expected?, actual?, severity?, context?, include_logs?}` | `201 BugReport` |
| GET | `/bug-reports` | — | `{items: BugReport[], total}` |
| GET | `/bug-reports/{id}` | — | `BugReport` |
| DELETE | `/bug-reports/{id}` | — | `204` |
| POST | `/bug-reports/{id}/files` | multipart `file` (скриншоты png/jpeg/webp ≤10 МБ; документы pdf/doc(x)/xls(x)/ppt(x)/rtf/txt/md/csv/json/zip/odt/ods/odp ≤25 МБ; ≤5 каждого типа) | `BugReport` |
| GET | `/admin/bug-reports` | `status?, severity?, limit?` | `{items, total}` (owner) |
| PATCH | `/admin/bug-reports/{id}` | `{status?, severity?}` | `BugReport` (owner) |
| GET | `/admin/bug-reports/export` | `status?, severity?` | ZIP (owner) |

## Администрирование биллинга (владелец)

| Метод | Путь | Параметры | Ответ |
|---|---|---|---|
| GET | `/admin/provider-billing` | `limit?` | `{items: ProviderBillingSnapshotRead[]}` |
| POST | `/admin/provider-billing/refresh` | `{period?, from?, to?, timezone?, group_by?}` | `201 ProviderBillingSnapshotRead` |
| GET | `/admin/provider-billing/reconcile` | — | `BillingReconciliation` |

`ProviderBilling` — ручной снимок фактического расхода из `GET /aitunnel/usage`
(истина провайдера). `GET .../reconcile` (BUG-025) сравнивает наш расчётный расход
(сообщения + изображения + TTS + STT + вспомогательные LLM) с последним снимком за
тот же период: `{snapshot_id, from_date, to_date, provider_total_rub, our_total_rub,
diff_rub, by_model[{model, ours_rub, provider_rub?, diff_rub?}], notes[]}`. Если в
снимке нет `from/to`, период оценивается по `period_preset` и времени снимка.

## Новости (Этап 4.5, Э2)

Все эндпоинты требуют вход и скоупятся по `user_id`. Источники — RSS/Atom (другие
`kind` зарезервированы). Загрузка проверяет URL на SSRF (только http(s), публичные адреса,
ограничение размера/редиректов). Новости дедуплицируются на пользователя по
`sha256(заголовок|url)`.

| Method | Path | Body / Query | Response |
|---|---|---|---|
| GET | `/news/sources` | — | `{items: NewsSource[], total}` |
| POST | `/news/sources` | `{kind?, name, url?, topics?, enabled?}` | `201 NewsSource` |
| PATCH | `/news/sources/{id}` | partial | `NewsSource` |
| DELETE | `/news/sources/{id}` | — | `204` |
| GET | `/news/items?topic=&unread_only=&source_id=&limit=&offset=` | — | `{items: NewsItem[], total}` |
| PATCH | `/news/items/{id}` | `{read: boolean}` | `NewsItem` |
| GET | `/news/digest?topics=&limit=` | — | `{sections: [{topic, items}], total}` |
| POST | `/news/fetch` | — | `{fetched, created, duplicates, errors[]}` |

`NewsItem`/`NewsSource` — модели `news_items`/`news_sources` (миграция `0060`). Скиллы
роли «Секретарь»: `list_news`, `news_digest`, `add_news_source` (safe), `remove_news_source`
(confirm).
