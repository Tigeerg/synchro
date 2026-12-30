export type SupportedLocale = 'ru' | 'en'

export interface User {
  id: string
  email: string
  display_name: string
  locale: SupportedLocale
  created_at: string
  /** Platform owner flag: only the owner can open the analytics screen. */
  is_owner: boolean
  /** API provider profile used by default for new chats without their own provider. Null means the server default. */
  default_provider_profile_id: string | null
  /** Image model used by default for new chats. Null means the server default. */
  default_image_model: string | null
  /** Account-level model preferences per task category (Step 2.6.11). */
  model_preferences: ModelPreferences
  /** Account tier negotiated at registration via an invite (Step 2.10.1): `byok` or `managed`. */
  tier?: string
  /** Assigned platform (owner-scoped) API key, if any. Null/undefined means the user brings their own key. */
  platform_provider_id?: string | null
}

/** Categories a user can pick default models for (Step 2.6.11). */
export type ModelPreferenceCategory =
  | 'text'
  | 'images'
  | 'videos'
  | 'transcriptions'
  | 'speech'

/** Per-category preference: the models made available and the one chosen by default. */
export interface ModelPreference {
  /** Model ids made available (e.g. shown in the chat settings pickers). */
  available: string[]
  /** The default model id, or null for the server/global default. */
  default: string | null
}

/** Account model preferences, keyed by category. */
export type ModelPreferences = Partial<Record<ModelPreferenceCategory, ModelPreference>>

/** One model from the per-category catalog (Step 2.6.11). */
export interface CatalogModel {
  id: string
  name: string
  category: string
  price_unit: string | null
  price_from: number | null
  price_to: number | null
  /** For text models: whether the model accepts image input (vision). */
  vision: boolean
  /** Accepted inputs (e.g. ["text","image"]) — Step 1.5 capability icons. */
  inputs?: string[]
  /** Produced outputs (e.g. ["text"]) — Step 1.5 capability icons. */
  outputs?: string[]
}

export interface Tokens {
  access_token: string
  refresh_token: string
  token_type: 'bearer'
  expires_in: number
}

export interface AuthResponse {
  user: User
  tokens: Tokens
}

export interface LoginRequest {
  email: string
  password: string
}

export interface RegisterRequest {
  email: string
  password: string
  display_name?: string
  locale?: SupportedLocale
  /** One-time registration invite code (Step 2.10.1), required when invite-only is on. */
  invite_code?: string
}

export interface PasswordChangeRequest {
  current_password: string
  new_password: string
}

export type OAuthProviderId = 'yandex' | 'mailru' | 'google'

export interface OAuthProvider {
  provider: OAuthProviderId
  enabled: boolean
}

export interface OAuthProviderList {
  items: OAuthProvider[]
}

export interface OAuthLink {
  provider: OAuthProviderId
  email: string | null
  display_name: string | null
  created_at: string
}

export interface OAuthLinkList {
  items: OAuthLink[]
}

export type ProviderKind = 'openai_compatible' | 'gemini_direct' | 'anthropic_direct'

export interface Model {
  id: string
  name: string
  provider: string
  /** Input price in ₽ per 1M tokens when known for this profile model. */
  input_price?: number | null
  /** Output price in ₽ per 1M tokens when known for this profile model. */
  output_price?: number | null
}

export interface ModelList {
  default_model: string
  provider: ProviderKind
  models: Model[]
  /** True when the server has routing enabled and can persist the "auto" model. */
  auto_routing?: boolean
}

/** One image-capable model from the shared catalog (Step 2.2.2). */
export interface ImageModel {
  id: string
  name: string
  /** Price per single generated image in RUB, or null when the provider catalog has no price. */
  price_rub: number | null
}

/** Response of `GET /image-models`: the shared image-model catalog. */
export interface ImageModelList {
  items: ImageModel[]
}

export interface ProviderProfile {
  id: string
  name: string
  kind: ProviderKind
  base_url: string | null
  has_key: boolean
  api_key_hint: string | null
  has_proxy?: boolean
  proxy_url_hint?: string | null
  rub_per_usd?: number | null
  models: string[]
  /** Text/chat models are `models`; the category-specific sets are added per category (Step 2.6.12). */
  image_models: string[]
  video_models: string[]
  /** Covers both `transcriptions` and `speech` catalog groups. */
  speech_models: string[]
  model_providers: Record<string, string>
  default_model: string
  /** Default model of each category, picked from that category's chosen pool (Step 2.6.12). */
  default_image_model: string | null
  default_video_model: string | null
  default_audio_model: string | null
  prices: Record<string, [number, number]>
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface ProviderProfileList {
  items: ProviderProfile[]
}

export interface ProviderProfileCreate {
  name: string
  kind: ProviderKind
  base_url?: string | null
  api_key?: string
  proxy_url?: string
  rub_per_usd?: number | null
  models: string[]
  image_models?: string[]
  video_models?: string[]
  speech_models?: string[]
  model_providers?: Record<string, string>
  default_model: string
  default_image_model?: string | null
  default_video_model?: string | null
  default_audio_model?: string | null
  prices?: Record<string, [number, number]>
  enabled?: boolean
}

export type ProviderProfileUpdate = Partial<ProviderProfileCreate>

export type PlatformProviderKind = ProviderKind

/** One platform (owner-scoped) API key for managed/trial users (Step 2.10.2, A2.1). */
export interface PlatformProvider {
  id: string
  name: string
  kind: PlatformProviderKind
  base_url: string | null
  models: string[]
  /** Category-specific model pools (mirrors ProviderProfile, Step 2.6.12). */
  image_models: string[]
  video_models: string[]
  speech_models: string[]
  default_model: string
  /** Default model of each category, picked from that category's chosen pool. */
  default_image_model: string | null
  default_video_model: string | null
  default_audio_model: string | null
  prices: Record<string, [number, number]> | null
  enabled: boolean
  /** Accounts assigned to this platform key. */
  assigned_users: number
  /** Cumulative spend of those accounts, RUB. */
  spent_rub: number
  has_key: boolean
  api_key_hint: string | null
  created_at: string
  updated_at: string
}

export interface PlatformProviderList {
  items: PlatformProvider[]
}

export interface PlatformProviderCreate {
  name: string
  kind: PlatformProviderKind
  base_url?: string | null
  models?: string[]
  image_models?: string[]
  video_models?: string[]
  speech_models?: string[]
  default_model?: string
  default_image_model?: string | null
  default_video_model?: string | null
  default_audio_model?: string | null
  prices?: Record<string, [number, number]> | null
  enabled?: boolean
  api_key: string
}

export type PlatformProviderUpdate = Partial<
  Omit<PlatformProviderCreate, 'api_key'> & { api_key?: string }
>

export interface ModelDiscoveryRequest {
  base_url?: string | null
  api_key?: string
  proxy_url?: string
  rub_per_usd?: number
  profile_id?: string
}

export interface DiscoveredModel {
  id: string
  provider: string | null
  category?: string | null
  selectable?: boolean
  price_unit?: string | null
  input_price: number | null
  output_price: number | null
  price_from?: number | null
  price_to?: number | null
  /** Accepted inputs, e.g. `['text']` or `['text','image']` for multimodal models. Default `['text']`. */
  inputs?: string[]
  /** Produced outputs, e.g. `['text']` or `['image']` for image-generation models. Default `['text']`. */
  outputs?: string[]
}

export interface ModelDiscoveryResult {
  models: string[]
  items: DiscoveredModel[]
  /** Currency of discovered prices: AITunnel is RUB, OpenRouter is USD. */
  price_currency?: 'RUB' | 'USD' | null
}

export interface Preset {
  key: string
  name: string
  description: string
  default_agent_keys: string[]
  /** Example tasks shown on the preset catalog page (Idea 2.1). */
  sample_tasks?: string[]
}

export interface PresetList {
  items: Preset[]
}

export interface Agent {
  key: string
  name: string
  description: string
  model_tier: 'reasoning' | 'code' | 'fast' | 'analysis'
  skills: string[]
}

export interface AgentList {
  items: Agent[]
}

export type SkillDanger = 'safe' | 'confirm' | 'critical'

export interface Skill {
  key: string
  name: string
  description: string
  danger: SkillDanger
  input_schema: Record<string, unknown>
}

export interface SkillList {
  items: Skill[]
}

/** A role inside a user preset: either a built-in catalog role or the user's own role. */
export interface UserPresetRole {
  /** Built-in catalog role key (from `GET /agents`). Null for a custom role. */
  role_key: string | null
  /** The user's own role key (from user-roles). Null for a catalog role. */
  user_role_key: string | null
  /** Extra skill keys added on top of the role's own skills. */
  extra_skills: string[]
  /** Per-role override text (user's own text; base prompts never leave the server). */
  overrides: string | null
  /** Optional model override; null means the role uses its default. */
  model: string | null
  position: number
  enabled: boolean
}

export interface UserPreset {
  id: string
  name: string
  description: string
  /** Built-in preset this was cloned from, null when created from scratch. */
  base_preset_key: string | null
  /** The user's own extra/overriding instructions (never the base system prompt). */
  override_instructions: string
  /** True replaces the base instructions, false appends. */
  replace_instructions: boolean
  enabled: boolean
  roles: UserPresetRole[]
  created_at: string
  updated_at: string
}

export interface UserPresetList {
  items: UserPreset[]
}

export interface UserPresetRoleInput {
  role_key?: string | null
  user_role_key?: string | null
  extra_skills?: string[]
  overrides?: string | null
  model?: string | null
  position?: number
  enabled?: boolean
}

export interface UserPresetCreate {
  name: string
  description?: string
  /** Set to duplicate a built-in preset (server copies its name/description + default roles). */
  base_preset_key?: string
  override_instructions?: string
  replace_instructions?: boolean
  enabled?: boolean
  roles?: UserPresetRoleInput[]
}

export type UserPresetUpdate = Partial<UserPresetCreate>

/** A role created by the user (stage 2.3): `system_prompt` here is the user's own text. */
export interface UserRole {
  id: string
  key: string
  name: string
  system_prompt: string
  skills: string[]
}

export interface UserRoleList {
  items: UserRole[]
}

export interface UserRoleCreate {
  name: string
  system_prompt: string
  skills?: string[]
}

export type UserRoleUpdate = Partial<UserRoleCreate>

/** A user-imported skill (Step S2 of the skill-trust plan): a parsed `SKILL.md`
 *  bound to a target role and limited to an allowlist of catalog tools. */
export interface UserSkill {
  id: string
  /** Stable key generated on the server when a skill is created/imported. */
  key: string
  name: string
  description: string
  /**
   * The parsed instruction body of the SKILL.md. Reads NEVER include this field
   * (deliberate per `docs/design/skills-platform-plan.md`): the backend does not
   * return it in `UserSkillRead` list/get/create/update/import shapes. It is only
   * meaningful in the write payloads (`UserSkillCreate`/`UserSkillUpdate`). Treat
   * it as absent when reading; do not seed editors from `created.instruction_body`.
   */
  instruction_body?: string
  /** Target catalog role key (from `GET /agents`). Null when bound to `user_role_key`. */
  role_key: string | null
  /** Target user role key (from user-roles). Null when bound to `role_key`. */
  user_role_key: string | null
  /** Catalog skill keys this user skill is allowed to call (the tool allowlist). */
  tool_allowlist: string[]
  /** Progressive-disclosure files (`references/...`, `scripts/...`, `assets/...`). */
  resources?: Record<string, string>
  enabled: boolean
  created_at: string
}

/** `GET /user-skills` returns `{items: UserSkill[]}`; accept a plain array too
 *  defensively in case the backend returns that shape. */
export type UserSkillListResponse = { items: UserSkill[] } | UserSkill[]

export interface UserSkillCreate {
  key?: string
  name: string
  description?: string
  instruction_body: string
  role_key?: string | null
  user_role_key?: string | null
  tool_allowlist?: string[]
  resources?: Record<string, string> | null
  enabled?: boolean
}

export type UserSkillUpdate = Partial<UserSkillCreate>

/** Body of `POST /user-skills/import`. */
export interface SkillImportPayload {
  source: 'text' | 'github_url'
  text?: string
  github_url?: string
  name?: string
  resources?: Record<string, string>
}

export interface SkillEvalCase {
  prompt: string
  expect?: string[]
  avoid?: string[]
}

export interface SkillEvalVariant {
  output: string
  passed: boolean
  matched: string[]
  missing: string[]
  avoided: string[]
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

export interface SkillEvalCaseResult {
  prompt: string
  expect: string[]
  avoid: string[]
  with_skill: SkillEvalVariant
  without_skill: SkillEvalVariant
}

export interface SkillEvalMetrics {
  total: number
  with_passed: number
  without_passed: number
  with_pass_rate: number
  without_pass_rate: number
  delta: number
  with_input_tokens: number
  without_input_tokens: number
  with_output_tokens: number
  without_output_tokens: number
  cost_rub: number
}

export interface SkillEvalResult {
  skill_id: string
  cases: SkillEvalCaseResult[]
  metrics: SkillEvalMetrics
  used_draft: boolean
}

export type ToolRunStatus = 'ok' | 'error' | 'pending'

export interface ToolRun {
  id: string
  skill_key: string
  arguments: Record<string, unknown>
  result: string | null
  status: ToolRunStatus
  error: string | null
  created_at: string
  completed_at: string | null
}

export interface ToolRunList {
  items: ToolRun[]
  total: number
}

export type ProjectMode = 'files' | 'code' | 'rules'

export interface Project {
  id: string
  name: string
  description: string | null
  /** Project goal shown to the roles (up to 4000 chars). Null when unset. */
  goal?: string | null
  /** Project accent color (`#rrggbb`) used to tell projects apart in the UI. */
  color: string | null
  /** Project mode: what the project works with (files / code / rules). Defaults to `files`. */
  mode: ProjectMode
  /** Free-form project rules shown to the model (up to 8000 chars). Null when unset. */
  instructions?: string | null
  /** The preset is defined per chat, not per project. Null when the project has none. */
  preset_key: string | null
  default_agent_key: string
  agent_keys: string[]
  provider_profile_id: string | null
  /** Per-role model overrides: `{ <agent_key>: <model_id> }`. Empty means every role uses the project default model. */
  agent_models?: Record<string, string>
  conversation_count: number
  created_at: string
  updated_at: string
}

export interface ProjectDetail extends Project {
  preset: Preset | null
  agents: Agent[]
  provider: ProviderProfile | null
}

export interface ProjectList {
  items: Project[]
}

export interface ProjectCreate {
  name: string
  description?: string | null
  /** Project goal sent to the roles (up to 4000 chars). Empty string is stored as null. */
  goal?: string | null
  /** Free-form project rules sent to the model. Empty string is stored as null. */
  instructions?: string | null
  /** Project accent color (`#rrggbb`) or null to use the neutral default. */
  color?: string | null
  mode?: ProjectMode
  preset_key?: string | null
  agent_keys?: string[]
  default_agent_key?: string
  provider_profile_id?: string | null
  agent_models?: Record<string, string>
  /** Client-generated token for double-submit protection (create only). */
  idempotency_key?: string | null
}

export type ProjectUpdate = Partial<ProjectCreate>

/** Decision of a project-scoped tool permission rule (Stage Э4.2). */
export type ToolPermissionDecision = 'allow' | 'ask' | 'deny'

/** Optional scope when approving a confirmation and remembering the rule. */
export type ToolRememberScope = 'project' | 'conversation' | 'turn'

/** Body of `POST /conversations/{id}/pending-tools/{pid}/resolve`. */
export interface PendingToolResolveInput {
  approve: boolean
  arguments?: Record<string, unknown>
  remember?: ToolRememberScope
}

/** One active project-scoped tool permission from `GET /projects/{id}/permissions`. */
export interface ToolPermission {
  id: string
  /** Catalog skill/tool key the rule applies to. */
  skill_key: string
  /** Resource scope (folder/prefix); empty string means every resource. */
  resource_pattern: string
  decision: ToolPermissionDecision
  created_at: string
  expires_at?: string | null
  revoked_at: string | null
}

/** Body of `PUT /projects/{id}/permissions` (upsert by skill + resource). */
export interface ToolPermissionSetInput {
  skill_key: string
  resource_pattern?: string
  decision: ToolPermissionDecision
}

/** Project hook lifecycle event (`.synchro/hooks.json`). */
export type ProjectHookEvent = 'pre_tool' | 'post_tool' | 'stop'

/** What a failing hook does: block the action/final answer or only warn. */
export type ProjectHookOnFailure = 'block' | 'warn'

/** One project hook from `GET/PUT /projects/{id}/hooks`. */
export interface ProjectHookSpec {
  name?: string
  event: ProjectHookEvent
  matcher?: string | string[]
  command: string[]
  timeout_seconds?: number
  on_failure?: ProjectHookOnFailure
}

/** Body of `PUT /projects/{id}/hooks`. */
export interface ProjectHooksPayload {
  hooks: ProjectHookSpec[]
}

/** Response of `GET/PUT /projects/{id}/hooks` (`error` is set for a broken file). */
export interface ProjectHooksResponse {
  hooks: ProjectHookSpec[]
  error: string | null
}

export interface Tag {
  id: string
  name: string
  color: string
}

export interface TagList {
  items: Tag[]
}

export type ConversationMode = 'standard' | 'flow'

/** How verbose answers should be. Null means the model's normal default. */
export type ConversationStyle = 'brief' | 'normal' | 'detailed'

export interface Conversation {
  id: string
  title: string
  mode: ConversationMode
  model: string
  system_prompt: string | null
  summary: string | null
  pinned: boolean
  archived: boolean
  tags: Tag[]
  message_count: number
  project_id: string | null
  agent_key: string | null
  preset_key: string | null
  project_name: string | null
  provider_profile_id: string | null
  style: ConversationStyle | null
  style_prompt?: string | null
  image_model: string | null
  /** Multi-step web research (Step 2.2.3 «Исследователь»): several searches and a cited report. */
  research_mode: boolean
  /** Plan/Act (stage 9): plan first, read-only until the plan is approved. */
  plan_mode: boolean
  /** Second-pass answer critic (stage 10b): check and revise the answer. */
  critic_mode: boolean
  /** Hidden system chat (e.g. the embedded assistant chat): not in the hub list. */
  hidden?: boolean
  /** Focus Chain: persistent plan of the chat. */
  plan?: PlanStep[] | null
  created_at: string
  updated_at: string
}

export type PlanStepStatus = 'pending' | 'in_progress' | 'done'

export interface PlanStep {
  text: string
  status: PlanStepStatus
}

export interface ConversationList {
  items: Conversation[]
  total: number
}

export interface FlowNote {
  id: string
  content: string
  created_at: string
  updated_at: string
}

export interface FlowNoteList {
  items: FlowNote[]
}

export interface PromoteRequest {
  project_id: string
  agent_key?: string
  /** A concrete message/flow exchange to move; absent means the last exchange. */
  message_id?: string
}

export interface CreateConversationRequest {
  title?: string
  model?: string
  system_prompt?: string
  project_id?: string
  agent_key?: string
  preset_key?: string
  /** Hidden system chat: kept out of the hub list, reachable by id. */
  hidden?: boolean
}

export interface UpdateConversationRequest {
  title?: string
  model?: string
  system_prompt?: string
  project_id?: string | null
  preset_key?: string | null
  agent_key?: string | null
  pinned?: boolean
  archived?: boolean
  provider_profile_id?: string | null
  /** How verbose answers should be. Absent means leave unchanged. */
  style?: ConversationStyle | null
  /** Free-form behaviour/presentation prompt (Flow). */
  style_prompt?: string | null
  /** Model used to generate images; null means the server default. */
  image_model?: string | null
  /** Multi-step web research (Step 2.2.3 «Исследователь»). */
  research_mode?: boolean
  /** Plan/Act (stage 9): plan first, read-only until the plan is approved. */
  plan_mode?: boolean
  /** Second-pass answer critic (stage 10b): check and revise the answer. */
  critic_mode?: boolean
  /** Hide/show a system chat in the hub list (e.g. the embedded assistant chat). */
  hidden?: boolean
  /** Files policy when moving into a project (B1-UI). */
  chat_files?: ChatFilesStrategy
  /** Only for `chat_files: 'sort'`: chat file path (or name) -> project folder. */
  chat_file_map?: Record<string, string>
}

export type ChatFilesStrategy = 'root' | 'chat_folder' | 'sort'

/** One persisted tool step (an OpenCode-style message part). */
export interface MessageStep {
  id: string
  skill: string
  status: 'running' | 'ok' | 'error' | 'pending'
  summary?: string | null
  detail?: string | null
}

/** Ordered assistant message part: text block, reasoning note or tool step. */
export interface MessagePart {
  type: 'text' | 'tool' | 'reasoning'
  text?: string | null
  tool_run_id?: string | null
  skill?: string | null
  status?: 'running' | 'ok' | 'error' | 'pending' | null
  summary?: string | null
  detail?: string | null
  /** Short safe action hint (search query, page host, file path…). */
  action?: string | null
}

export interface Message {
  id: string
  conversation_id: string
  sequence: number
  role: 'user' | 'assistant'
  content: string
  model: string | null
  input_tokens: number
  output_tokens: number
  cost_rub: number
  created_at: string
  steps?: MessageStep[]
  parts?: MessagePart[]
}

export interface MessageList {
  items: Message[]
  has_more: boolean
}

/** A child thread forked from a main-stream message (Step 2.8 branching). */
export interface BranchRead {
  id: string
  conversation_id: string
  parent_message_id: string
  title: string
  message_count: number
  created_at: string
  updated_at: string
  /** Execution state for parallel / mid-turn branches (3.3 B2). */
  run_status?: 'idle' | 'running' | 'done' | 'failed'
  started_at?: string | null
  finished_at?: string | null
}

export interface BranchList {
  items: BranchRead[]
}

export interface BranchCreateRequest {
  parent_message_id: string
}

export interface BranchMergeRequest {
  content: string
}

export interface SearchHit {
  conversation_id: string
  conversation_title: string
  message_id: string
  role: 'user' | 'assistant'
  snippet: string
  created_at: string
}

export interface SearchResponse {
  items: SearchHit[]
}

export interface UsageSummary {
  input_tokens: number
  output_tokens: number
  cost_rub: number
  messages: number
  /** Number of generated images (Step 2.2.2 image usage). */
  image_count: number
  /** Cost of generated images in rubles. */
  image_cost_rub: number
  /** Characters synthesized by server TTS (optional for backward-compatible fixtures). */
  tts_characters?: number
  /** Cost of server TTS synthesis in rubles (optional for backward-compatible fixtures). */
  tts_cost_rub?: number
  /** Whole seconds of audio recognized by server STT (optional for backward-compatible fixtures). */
  stt_seconds?: number
  /** Cost of server STT recognition in rubles (optional for backward-compatible fixtures). */
  stt_cost_rub?: number
}

export interface ConversationUsage {
  input_tokens: number
  output_tokens: number
  cost_rub: number
  messages: number
  /** Number of generated images (optional for backward-compatible fixtures). */
  image_count?: number
  /** Cost of generated images in rubles (optional for backward-compatible fixtures). */
  image_cost_rub?: number
}

/** Per-part token breakdown of the context that will be sent to the model (Step 2.6.8). */
export interface ConversationContextParts {
  system: number
  memory: number
  recent: number
  attachments: number
  rules: number
}

/** Context-window fill for an open chat (Step 2.6.8), from `GET /conversations/{id}/context`. */
export interface ConversationContext {
  model: string
  used_tokens: number
  limit_tokens: number
  /** used / limit * 100, rounded to 0.1. */
  percent: number
  parts: ConversationContextParts
}

export interface ProjectUsagePeriod {
  days: number
  from: string
  to: string
}

export interface ProjectUsageTotals {
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

/** Usage of one conversation inside a project (Step 2.7.2 project usage). */
export interface ProjectUsageConversation {
  conversation_id: string
  title: string
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

/** Aggregate usage of a project over the selected period (Step 2.7.2). */
export interface ProjectUsage {
  period: ProjectUsagePeriod
  totals: ProjectUsageTotals
  by_conversation: ProjectUsageConversation[]
}

/**
 * Project workspace (Stage A2): plan, materials and team of one project.
 * The feature is gated server-side by `project_workspace_enabled`; every
 * `/projects/{id}/...` workspace route answers `404` while it is off.
 */
export type WorkItemStatus = 'proposed' | 'ready' | 'in_progress' | 'review' | 'accepted'
export type WorkItemPriority = 'low' | 'normal' | 'high' | 'urgent'
/** Orthogonal hold reason, independent of `status`. */
export type WorkItemHold = 'none' | 'waiting_user' | 'blocked' | 'error' | 'cancelled'
export type WorkItemAssigneeKind = 'agent' | 'human'
/** How a work item uses a material. */
export type WorkItemMaterialRole = 'source' | 'input' | 'output'
/** Material classification shown as a group in the Materials tab. */
export type MaterialKind = 'source' | 'working' | 'result' | 'archive'

/** `GET /projects/{id}/workspace` — always 200, drives the tab visibility. */
export interface ProjectWorkspaceConfig {
  enabled: boolean
}

export interface WorkItemMaterial {
  file_id: string
  name: string
  path: string
  role: string
  material_kind: string
}

export interface WorkItem {
  id: string
  project_id: string
  title: string
  goal: string | null
  expected_result: string | null
  status: string
  hold: string
  assignee_kind: string | null
  assignee_ref: string | null
  reviewer_kind: string | null
  reviewer_ref: string | null
  position: number
  priority?: WorkItemPriority
  dependencies: string[]
  result_summary: string | null
  result_file_id: string | null
  run_id: string | null
  conversation_id?: string | null
  created_at: string
  updated_at: string
  materials: WorkItemMaterial[]
}

export interface WorkItemEvent {
  id: string
  kind: string
  message: string | null
  created_at: string
}

export interface WorkItemDetail extends WorkItem {
  events: WorkItemEvent[]
}

export interface WorkItemMaterialInput {
  file_id: string
  role: WorkItemMaterialRole
}

export interface WorkItemCreateInput {
  title: string
  goal?: string | null
  expected_result?: string | null
  status?: WorkItemStatus
  assignee_kind?: WorkItemAssigneeKind | null
  assignee_ref?: string | null
  reviewer_kind?: WorkItemAssigneeKind | null
  reviewer_ref?: string | null
  position?: number | null
  priority?: WorkItemPriority
  dependencies?: string[]
  materials?: WorkItemMaterialInput[]
}

export interface WorkItemUpdateInput {
  title?: string
  goal?: string | null
  expected_result?: string | null
  status?: WorkItemStatus
  hold?: WorkItemHold
  assignee_kind?: WorkItemAssigneeKind | null
  assignee_ref?: string | null
  reviewer_kind?: WorkItemAssigneeKind | null
  reviewer_ref?: string | null
  position?: number | null
  priority?: WorkItemPriority
  dependencies?: string[]
  materials?: WorkItemMaterialInput[]
  result_summary?: string | null
}

/** Body of `POST .../request-changes`. */
export interface WorkItemChangesInput {
  notes: string
  to_status?: 'ready' | 'in_progress'
}

/** Result of `POST /projects/{id}/work-items/{item_id}/run` (Stage A3, HTTP 202). */
export interface WorkItemRunResult {
  queue_item_id: string
  /** Null while the queued run has not been claimed by a worker yet. */
  run_id: string | null
  status: string
}

/** Result of `POST /projects/{id}/work-items/{item_id}/cancel` (Stage A3). */
export interface WorkItemCancelResult {
  cancelled: boolean
}

/** A compact `{id,title,status}` reference used by overview and team. */
export interface OverviewItem {
  id: string
  title: string
  status: string
}

/** Computed project state (`GET /projects/{id}/workspace/overview`). */
export interface ProjectWorkspaceOverview {
  goal: string | null
  description: string | null
  now: OverviewItem[]
  next: OverviewItem[]
  needs_decision: OverviewItem[]
  blocked: OverviewItem[]
  stage: number
  total: number
  last_decisions: string[]
  last_results: string[]
}

export interface TeamMember {
  kind: WorkItemAssigneeKind
  ref: string
  name: string
  responsibility: string | null
  model: string | null
  skills: string[]
  hands_off_to: string | null
  reviews: string | null
  active_items: number
  state: string
  project_title?: string | null
  reports_to?: string | null
  project_skills?: string[]
}

export interface ProjectTeamMemberUpdate {
  project_title?: string | null
  responsibility?: string | null
  reports_to?: string | null
  hands_off_to?: string | null
  reviews?: string | null
  project_skills?: string[]
}

export interface ProjectTeam {
  members: TeamMember[]
  human_invites_available: boolean
}

export interface ProjectMaterial {
  id: string
  name: string
  path: string
  mime: string
  size_bytes: number
  material_kind: string
  updated_at: string
}

export interface ProjectMaterials {
  source: ProjectMaterial[]
  working: ProjectMaterial[]
  result: ProjectMaterial[]
  archive: ProjectMaterial[]
  toc: string[]
}

export interface ProjectMaterialContext {
  file_id: string
  used_in: OverviewItem[]
  replaces: string[]
  versions: number
}

export type SuggestionKind = 'idea' | 'task' | 'plan_change' | 'decision'

/** A project inbox suggestion (Stage A2): the plan is not changed until it is accepted. */
export interface ProjectSuggestion {
  id: string
  project_id: string
  kind: string
  content: string
  status: string
  created_at: string
}

export interface SuggestionCreateInput {
  kind: SuggestionKind
  content: string
  conversation_id?: string
}

export interface SuggestionAcceptInput {
  create_item?: boolean
}

/** An agent device ("home PC") with a long-lived key. */
export interface DeviceKey {
  id: string
  name: string
  key_prefix: string
  last_used_at: string | null
  created_at: string
}

export interface DeviceKeyList {
  items: DeviceKey[]
}

/** Returned by device creation: the full key is included only once. */
export interface DeviceKeyCreated {
  device: DeviceKey
  key: string
}

/** SSH connection profile (Step 3.7): auth material is never returned. */
export interface ServerConnection {
  id: string
  name: string
  host: string
  port: number
  username: string
  auth_kind: 'key' | 'password'
  has_auth: boolean
  auth_hint: string | null
  note: string | null
  created_at: string
  updated_at: string
}

export interface ServerConnectionList {
  items: ServerConnection[]
}

export interface ServerConnectionCreateInput {
  name: string
  host: string
  port?: number
  username: string
  auth_kind: 'key' | 'password'
  key?: string
  passphrase?: string
  password?: string
  note?: string
}

export interface SSHTestResult {
  ok: boolean
  detail: string
}

export type TuningKind = 'answer' | 'skills'

export interface AgentTuningItem {
  kind: TuningKind
  instructions: string
  summary: string | null
  applied_at: string
}

export interface AgentTuningState {
  items: AgentTuningItem[]
  stock: Record<string, string>
}

export interface AgentTuningProposal {
  kind: TuningKind
  summary: string
  instructions: string
  traces: number
  conditions: string[]
  usage: { input_tokens: number; output_tokens: number; cost_rub: number }
}

/** Durable memory kind (fact / preference / decision). */
export type MemoryKind = 'fact' | 'preference' | 'decision'

/** One saved user/project memory from `GET /memories`. */
export interface MemoryItem {
  id: string
  content: string
  kind: MemoryKind
  project_id: string | null
  source: string
  created_at: string
  updated_at: string
}

export interface MemoryList {
  items: MemoryItem[]
}

export interface MemoryCreateInput {
  content: string
  kind: MemoryKind
  project_id?: string | null
}

/** Explicit per-message action: check with the critic or rewrite. */
export type MessageRefineMode = 'check' | 'rewrite'

export interface MessageRefineResult {
  message_id: string
  changed: boolean
  content: string
  issues: string[]
  usage: { input_tokens: number; output_tokens: number; cost_rub: number }
}

export interface SecretFinding {
  kind: 'private_key' | 'password' | 'token' | 'api_key'
  label: string
  start: number
  end: number
  masked: string
  hints?: {
    host?: string | null
    port?: number
    username?: string | null
  }
}

export type AgentTaskStatus = 'queued' | 'sent' | 'running' | 'ok' | 'failed' | 'cancelled'

/** A task sent to an agent device (Step 3, agent tasks). */
export interface AgentTask {
  id: string
  device_id: string
  kind: string
  argv: string[]
  cwd: string | null
  timeout_seconds: number
  status: AgentTaskStatus
  exit_code: number | null
  output: string | null
  error: string | null
  created_at: string
  updated_at: string
}

export interface AgentTaskList {
  items: AgentTask[]
}

/** Feature flags from `GET /agent-runs/config` (Stage 3.2 durable queue). */
export interface AgentRunsConfig {
  /** When true the client should send through `POST /conversations/{id}/turns`. */
  queue_enabled: boolean
  /** When true the run journal is written (runs/events are observable). */
  journal_enabled: boolean
}

/** Result of `POST /conversations/{id}/turns` (durable queue, HTTP 202). */
export interface TurnAccepted {
  queue_item_id: string
  /** Null while the queue item is still waiting (`queued`) for a worker. */
  run_id: string | null
  status: string
  /** 1-based position in the chat queue, 0 when not queued. */
  queue_position: number
}

/**
 * Result of `POST /agent-runs/{id}/cancel` (durable queue, Stage 3.2). `status`
 * is the run's status after the request; `cancelled` is true when the run (or a
 * linked queue item) was actually cancelled, false when it had already finished.
 */
export interface AgentRunCancelResult {
  run_id: string
  status: AgentRunStatus
  cancelled: boolean
}

/** Lifecycle state of a durable agent run. */
export type AgentRunStatus =
  | 'queued'
  | 'running'
  | 'awaiting_confirmation'
  | 'awaiting_input'
  | 'done'
  | 'failed'
  | 'cancelled'
  | 'unknown'

/** State of one durable run from `GET /agent-runs/{id}` (Stage 3.2). */
export interface AgentRun {
  id: string
  conversation_id: string
  status: AgentRunStatus
  model: string
  /** Last event sequence already persisted for this run. */
  last_seq: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
  /** Checkpointed assistant text while the run is still going; null when done. */
  partial_text: string | null
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

/**
 * The run a chat is waiting on, from `GET /conversations/{id}/active-run`
 * (Stage 3). Lets a second device/browser with no local state discover an
 * in-flight turn. All fields are null when the queue is disabled or idle.
 */
export interface ActiveRunState {
  /** The durable run id, or null while the turn is still only queued. */
  run_id: string | null
  /** The durable queue item backing the turn (null once a run exists). */
  queue_item_id: string | null
  /** Run/queue item status (`queued`, `running`, `awaiting_confirmation`, …) or null. */
  status: string | null
  /** Last event seq already persisted for the run (resume cursor); 0 when none. */
  last_seq: number
}

/** One ordered event from `GET /agent-runs/{id}/events` or its SSE projection. */
export interface AgentRunEvent {
  seq: number
  /** Event name, e.g. `tool` or a terminal status (`done`/`failed`/...). */
  type: string
  payload: Record<string, unknown>
  created_at: string
}

/** One durable queue item from `GET /conversations/{id}/turns`. */
export interface QueueItem {
  id: string
  conversation_id: string
  status: string
  mode: string
  content_preview: string
  run_id: string | null
  attempts: number
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface HealthResponse {
  status: 'ok' | string
  version: string
  environment: string
  provider: string
}

export interface StreamUsage {
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

export interface StreamMeta {
  conversation_id: string
  user_message_id: string
  model: string
}

export interface StreamDone {
  message_id: string
  model: string
  title: string
  usage: StreamUsage
}

export interface StreamErrorPayload {
  code: string
  message: string
}

export type StreamToolPhase = 'start' | 'done'
export type StreamToolStatus = 'running' | 'ok' | 'error' | 'pending'

export interface StreamToolEvent {
  phase: StreamToolPhase
  skill: string
  status: StreamToolStatus
  /** Provider/tool-call id: separates repeated calls of the same skill. */
  callId?: string
  summary?: string
  detail?: string
  /** Short safe action hint (search query, page host, file path…). */
  action?: string
  /** Set for a confirm-gated call awaiting the user's decision. */
  pendingToolId?: string
  /** Tool arguments awaiting confirmation (shown in the approve dialog). */
  arguments?: Record<string, unknown>
}

export type PendingToolStatus =
  | 'pending'
  | 'executing'
  | 'approved'
  | 'rejected'
  | 'failed'
  | 'unknown'

/** One durable confirmation action (list/get/resolve share this shape). */
export interface PendingToolAction {
  id: string
  skill_key: string
  summary: string
  arguments: Record<string, unknown>
  status: PendingToolStatus
  result: string | null
  detail: string | null
  created_at: string
  started_at: string | null
  resolved_at: string | null
  already_resolved: boolean
  conflict: boolean
}

export type ExtractStatus = 'pending' | 'ready' | 'failed' | 'unsupported'
export type ExtractPolicy = 'secrets' | 'pii' | 'strict'

export interface WorkspaceFile {
  id: string
  path: string
  name: string
  mime: string
  size_bytes: number
  created_at: string
  updated_at: string
  /** Text-extraction status (set by the backend; always present for saved files). */
  extract_status: ExtractStatus
  /** Human-readable extraction error, only set when status is failed. */
  extract_error: string | null
  /** When the extracted (anonymized) text became ready. */
  extracted_at: string | null
  /** Current logical file version (1, 2, ...); optional for old fixtures. */
  version?: number
  /** Shared id of all versions of this logical file. */
  file_group_id?: string | null
  /** Id of the previous version, if this version replaced one. */
  replaces_id?: string | null
}

/** One entry in a project file's version history. */
export interface WorkspaceFileVersion {
  id: string
  version: number
  size_bytes: number
  sha256: string
  mime: string
  created_at: string
  is_current: boolean
}

export interface ExtractedText {
  status: ExtractStatus
  /** Anonymized text, null while pending or on failure. */
  text: string | null
  redactions: number
  policy: ExtractPolicy
  meta: Record<string, unknown>
  error: string | null
}

/** One cell from the server-side table viewer (XLSX/CSV, Step 3.5.1 T1). */
export interface SheetCell {
  address: string
  row: number
  col: number
  value: string | number | boolean | null
  /** Formula text (e.g. `=SUM(B2:D2)`); preview values are approximate (T3). */
  formula: string | null
  /** Approximate formula value computed by the bounded server evaluator. */
  computed_value?: string | number | boolean | null
  computed_status?: 'ok' | 'unsupported' | 'error' | null
  type: 'empty' | 'string' | 'number' | 'boolean' | 'date' | 'formula' | 'error'
  bold: boolean
  italic: boolean
  align: 'left' | 'center' | 'right' | 'justify' | null
  number_format: string | null
}

export interface SheetComment {
  address: string
  text: string
}

export interface SheetData {
  name: string
  rows: number
  cols: number
  column_widths: Record<string, number>
  merged_ranges: string[]
  comments: SheetComment[]
  cells: SheetCell[]
  truncated: boolean
}

export interface SheetViewerData {
  filename: string
  format: string
  sheets: SheetData[]
  truncated: boolean
}

export interface WorkspaceFileLimits {
  max_file_bytes: number
  max_project_bytes: number
  max_files: number
}

export interface WorkspaceFileList {
  items: WorkspaceFile[]
  total: number
  used_bytes: number
  limits: WorkspaceFileLimits
  /** Every folder path (all ancestors), including empty marker-only folders. */
  folders?: string[]
}

export interface MovePreview {
  /** Relative paths the server would move on attach (empty in a project). */
  chat_files: string[]
  project_has_files: boolean
  project_folders: string[]
}

export type AttachmentExtractStatus = 'none' | 'pending' | 'ready' | 'failed'

/**
 * A project file attached to a conversation. After a message is sent the server
 * binds every still-free attachment (`message_id == null`) to that message, so
 * free attachments show above the composer and bound ones under the message.
 */
export interface AttachmentRead {
  id: string
  file_id: string
  name: string
  path: string
  /** MIME type of the attached file, e.g. `image/png` (used to render image thumbnails). */
  mime: string
  size_bytes: number
  extract_status: AttachmentExtractStatus
  /** Message this attachment was sent with; null/undefined while still free. */
  message_id?: string | null
  created_at: string
}

export interface AttachmentList {
  items: AttachmentRead[]
}

/** 1-based line range cited in an assistant answer (Step 5.5b). */
export interface LineRange {
  start: number
  end: number
}

/** A checkpointed snapshot of a generated file (rollback history). */
export interface FileVersion {
  id: string
  name: string
  path: string
  mime: string
  size_bytes: number
  reason: string
  created_at: string
}

export interface FileVersionList {
  items: FileVersion[]
}

/**
 * Canonical diagram model (D2/D3): a title, a layout direction and a set of
 * nodes and edges. The server owns the conversion between this model and the
 * `.drawio` source attached to a conversation.
 */
export interface DiagramNode {
  id: string
  label: string
  group?: string
  x?: number
  y?: number
  w?: number
  h?: number
}

export interface DiagramEdge {
  from: string
  to: string
  label?: string
}

export interface DiagramModel {
  title: string
  /** Layout direction, e.g. `vertical` or `horizontal`. */
  direction: string
  nodes: DiagramNode[]
  edges: DiagramEdge[]
}

/** Body of the `replace.json` endpoint: give either the source XML or a model. */
export type DiagramReplacePayload = { drawio: string } | { model: DiagramModel }

export interface AnalyticsPeriod {
  days: number
  from: string
  to: string
}

/** Approximate cost split by the users' current account tier (Step 2.14). */
export interface AnalyticsTierSplit {
  /** Spend attributed to `managed`/`trial` accounts (platform keys + quotas). */
  platform_cost_rub: number
  /** Spend attributed to bring-your-own-key (`byok`) accounts. */
  byok_cost_rub: number
}

export interface AnalyticsTotals {
  users: number
  conversations: number
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
  /**
   * Approximate split of `cost_rub` by the users' CURRENT account tier
   * (managed/trial → platform keys, else byok). Optional for backward
   * compatibility with older snapshots and fixtures.
   */
  by_tier?: AnalyticsTierSplit
}

export interface AnalyticsUser {
  user_id: string
  email: string
  display_name: string
  conversations: number
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
  last_activity: string | null
}

export interface AnalyticsProject {
  project_id: string | null
  name: string
  preset_key: string | null
  conversations: number
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

export interface AnalyticsPreset {
  preset_key: string
  conversations: number
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
  avg_cost_per_message: number
}

export interface AnalyticsModel {
  model: string
  messages: number
  input_tokens: number
  output_tokens: number
  cost_rub: number
}

export interface AnalyticsDaily {
  date: string
  messages: number
  cost_rub: number
}

export interface AnalyticsResponse {
  period: AnalyticsPeriod
  totals: AnalyticsTotals
  users: AnalyticsUser[]
  projects: AnalyticsProject[]
  presets: AnalyticsPreset[]
  models: AnalyticsModel[]
  daily: AnalyticsDaily[]
}

/** Monthly quota of a user: token/cost limits and current month usage (Step 2.10). */
export interface QuotaRead {
  user_id: string
  email: string
  /** Monthly token limit; null means unlimited. */
  monthly_token_limit: number | null
  /** Monthly cost limit in rubles; null means unlimited. */
  monthly_cost_limit: number | null
  /** Tokens used so far this calendar month. */
  used_tokens: number
  /** Cost used so far this calendar month, in rubles. */
  used_cost_rub: number
}

export interface QuotaList {
  items: QuotaRead[]
}

/** Account tier negotiated at registration via an invite (Step 2.10.1). */
export type InviteTier = 'byok' | 'managed'

/** Lifecycle state of an invite, derived by the backend from use/expiry/revocation. */
export type InviteStatus = 'active' | 'used_up' | 'expired' | 'revoked'

/** Read model of an invite. */
export interface InviteRead {
  id: string
  /** Masked code, e.g. `••••-4F2K`. */
  code_hint: string
  /**
   * Decrypted plaintext code. Returned by the owner-only list when the owner
   * may see it; `null` otherwise (show `code_hint` instead).
   */
  code: string | null
  /**
   * Registration link for the code, e.g. `/register?invite=<code>`.
   * `null` when no code is available.
   */
  link: string | null
  /** Account tier (always `byok` for now; kept informational). */
  tier: InviteTier
  /** Maximum uses; 0 means unlimited. */
  max_uses: number
  used_count: number
  revoked: boolean
  expires_at: string | null
  note: string | null
  created_at: string
  status: InviteStatus
}

/** Payload to create an invite (owner-only). */
export interface InviteCreate {
  /** Maximum uses; 0 means unlimited (until expiry). */
  max_uses: number
  /** ISO timestamp; null/absent means no expiry. */
  expires_at?: string | null
  /** Optional human note shown in the invitation. */
  note?: string | null
}

/** Payload to edit an existing invite (owner-only). Omitted fields stay unchanged. */
export interface InviteUpdate {
  max_uses?: number
  expires_at?: string | null
  note?: string | null
}

/** Result of creating an invite: the plaintext code and link are returned only once. */
export interface InviteCreated extends InviteRead {
  code: string
  link: string
}

export interface InviteList {
  items: InviteRead[]
}

/** Payload for `POST /admin/provider-billing/refresh`. */
export interface ProviderBillingRefreshRequest {
  /** AITunnel usage period, e.g. `30d`. Mutually exclusive with `from`/`to`. */
  period?: string
  from?: string | null
  to?: string | null
  timezone?: string
  /** One or two comma-joined dims, e.g. `day,model`. */
  group_by?: string
}

/**
 * A stored usage snapshot pulled from the owner's AITunnel provider.
 * `cost_rub` is the provider's ACTUAL billable spend (facts), distinct from our
 * internal estimate of model cost.
 */
export interface ProviderBillingSnapshot {
  id: string
  provider_profile_id: string | null
  period_preset: string | null
  group_by: string
  timezone: string
  from_date: string | null
  to_date: string | null
  requests: number
  /** Decimal serialized as a string by the API; coerce before arithmetic. */
  cost_rub: number | string
  tool_cost_rub: number | string
  log_cost_rub: number | string
  cache_savings_rub: number | string
  discount_savings_rub: number | string
  prompt_tokens: number
  completion_tokens: number
  cached_tokens: number
  reasoning_tokens: number
  /** Raw usage rows (e.g. per day+model). Shape depends on `group_by`. */
  data: Array<Record<string, unknown>> | null
  created_at: string
}

export interface ProviderBillingList {
  items: ProviderBillingSnapshot[]
}

/** Fields that can be updated for a user's quotas. Absent or null values remove the limit. */
export interface QuotaUpdate {
  monthly_token_limit?: number | null
  monthly_cost_limit?: number | null
}

/** Admin password reset: without `new_password` the server generates one. */
export interface AdminPasswordResetRequest {
  new_password?: string | null
}

/** Result of an admin password reset: the account email and the effective password. */
export interface AdminPasswordResetResponse {
  email: string
  password: string
}

/** Account access tier for the platform owner (Step 2.10.2, A2.3). */
export type Tier = 'byok' | 'managed' | 'trial'

/** One user row in the owner-only «Users» admin tab (Step 2.10.2, A2.3). */
export interface AdminUser {
  id: string
  email: string
  display_name: string
  tier: Tier
  is_owner: boolean
  is_active: boolean
  /** Assigned platform key (managed/trial), if any. */
  platform_provider_id: string | null
  platform_provider_name: string | null
  /** ISO timestamp when the trial ends; null when not on a trial. */
  trial_until: string | null
  monthly_token_limit: number | null
  monthly_cost_limit: number | null
  used_tokens: number
  used_cost_rub: number
  created_at: string
  last_activity: string | null
}

export interface AdminUserList {
  items: AdminUser[]
}

/** Partial fields accepted by `PATCH /admin/users/{id}/access`. */
export interface AdminUserAccessUpdate {
  tier?: Tier
  platform_provider_id?: string | null
  trial_until?: string | null
  is_active?: boolean
}

/**
 * Per-user preset access (Step A4). An empty `preset_keys` list means the user
 * can use every preset (unrestricted); any keys means only those presets.
 */
export interface PresetAccess {
  user_id: string
  preset_keys: string[]
}

/** Default access tier a new account gets (Step A5.3, «Настройки» tab). */
export type DefaultTier = 'byok' | 'managed' | 'trial'

/** The part of the server settings that the owner can change (stored in the DB). */
export interface AdminSettingsEditable {
  /** «Только по инвайтам» — forbid open registration. */
  invite_only: boolean
  default_tier: DefaultTier
  /** Leading quota fields are optional; `null` means no limit. */
  default_quota_tokens: number | null
  default_quota_rub: number | null
  trial_days: number
  trial_quota_tokens: number | null
  trial_quota_rub: number | null
}

/** Owner-only server settings (Step A5.3): editable + read-only env-derived values. */
export interface AdminSettings {
  editable: AdminSettingsEditable
  read_only: {
    /** Product edition from `SYNCHRO_EDITION` (base/business). */
    edition: string
    /** `kind` of the default provider (e.g. `openai_compatible`), when configured. */
    default_provider?: string
    /** Default chat model, when configured. */
    default_model?: string
    /** Where the default provider key comes from. */
    default_provider_source?: 'platform' | 'env'
    /** Human-readable provider name, when available. */
    default_provider_name?: string | null
    [key: string]: unknown
  }
}

/** Partial editable settings accepted by `PATCH /admin/settings`. */
export type AdminSettingsPatch = Partial<AdminSettingsEditable>

/** One row of the owner-only admin audit log (Step A5.3, «Аудит» tab). */
export interface AdminAuditEntry {
  id: string
  created_at: string
  actor_id: string
  actor_email: string
  action: string
  target_type: string
  target_id: string
  details: unknown
}

export interface AdminAuditList {
  items: AdminAuditEntry[]
  total: number
}

/** Filters accepted by `GET /admin/audit`. */
export interface AdminAuditQuery {
  action?: string
  actor_id?: string
  from?: string
  to?: string
  limit?: number
  offset?: number
}

export type DiagnosticsLogService = 'backend' | 'web' | 'caddy'

export interface DiagnosticsMemoryStats {
  total_bytes: number
  used_bytes: number
  /** Bytes the backend reports as currently available, when provided. */
  available_bytes?: number
  swap_total_bytes: number
  swap_used_bytes: number
}

export interface DiagnosticsDiskStats {
  total_bytes: number
  used_bytes: number
  /** Bytes the backend reports as currently available, when provided. */
  available_bytes?: number
  /** Backend-reported usage share (0..100), when provided. */
  use_percent?: number
}

export interface DiagnosticsContainer {
  name: string
  cpu_percent: number
  memory: string
  state: string
}

export interface DiagnosticsSnapshot {
  collected_at: string
  /** Snapshot older than ~2 minutes: the data may no longer reflect the server. */
  stale: boolean
  host: {
    uptime_seconds: number
    /** Logical CPU cores available on the host. */
    cpu_count: number
    /** Actual CPU usage share (0..100). May be 0 for older data. */
    cpu_percent: number
    /** 1 / 5 / 15 minute load averages. */
    load: [number, number, number]
    memory: DiagnosticsMemoryStats
    disk: DiagnosticsDiskStats
  }
  containers: DiagnosticsContainer[]
  app: {
    version: string
    migration: string
    provider: string
  }
  db: {
    size_bytes: number
    users: number
    conversations: number
    messages: number
  }
}

export interface DiagnosticsLog {
  service: DiagnosticsLogService
  text: string
}

/** One history.jsonl line: compact metrics at a minute granularity. */
export interface DiagnosticsSample {
  t: string
  /** Actual CPU usage share (0..100). May be 0 for older data. */
  cpu_percent: number
  load1: number
  load5: number
  load15: number
  cpu_count: number
  memory_percent: number
  swap_percent: number
  disk_percent: number
  container_cpu_max: number
}

/** Peak values over the selected history period. */
export interface DiagnosticsPeaks {
  /** Actual CPU usage share peak (0..100). May be 0 for older data. */
  cpu_percent: number
  load1: number
  load5: number
  load15: number
  memory_percent: number
  disk_percent: number
  container_cpu_max: number
}

/** Fresh snapshot of the shared parser worker limiter (H1/H4). */
export interface DiagnosticsWorkers {
  at: string
  limit: number
  memory_limit_mb: number
  queue_timeout_seconds: number
  active: number
  waiting: number
  peak_active: number
  peak_waiting: number
  total: number
  rejected: number
  failed: number
  warning: string | null
}

export interface DiagnosticsHistory {
  hours: number
  points: number
  samples: DiagnosticsSample[]
  peaks: DiagnosticsPeaks
}

/** Result of a data import: how many entities were created and which were skipped. */
export interface ImportReport {
  projects: number
  conversations: number
  messages: number
  branches: number
  flow_notes: number
  files: number
  provider_profiles: number
  /** Human-readable reasons for items that were skipped, e.g. an oversized file. */
  skipped: string[]
}

/** A server-side neural (Piper) voice available for TTS. */
export interface SpeechVoice {
  id: string
  label: string
}

export interface SpeechVoiceList {
  items: SpeechVoice[]
}

/** Metered server-side TTS spend for the current user (Yandex SpeechKit). */
export interface SpeechUsage {
  characters: number
  cost_rub: number
  month_characters: number
  month_cost_rub: number
}

/** Server-side speech recognition (STT) availability. */
export interface SpeechSttCapabilities {
  enabled: boolean
  sample_rate: number
}

// --- Personal assistant (Step 4.5.1): tasks / goals / events / notes ---------

export type TaskPriority = 'low' | 'medium' | 'high'
export type TaskStatus = 'open' | 'in_progress' | 'needs_info' | 'done'
export type TaskDueWindow = 'week' | 'month' | 'quarter'
export type TaskKind = 'item' | 'heading'

export interface AssistantTaskList {
  id: string
  title: string
  description: string | null
  position: number
  created_at: string
  updated_at: string
}

export interface TaskListCollection {
  items: AssistantTaskList[]
}

export interface Task {
  id: string
  title: string
  description: string | null
  priority: TaskPriority
  due_at: string | null
  due_window: TaskDueWindow | null
  due_note: string | null
  status: TaskStatus
  category: string | null
  recurrence: Record<string, unknown> | null
  goal_id: string | null
  event_id: string | null
  project_id: string | null
  conversation_id: string | null
  kind: TaskKind
  list_id: string | null
  position: number
  labels?: string[]
  parent_id?: string | null
  reminder_at?: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface TaskList {
  items: Task[]
  total: number
}

export interface TaskInput {
  title: string
  description?: string | null
  priority?: TaskPriority
  due_at?: string | null
  due_window?: TaskDueWindow | null
  due_note?: string | null
  category?: string | null
  goal_id?: string | null
  event_id?: string | null
  kind?: TaskKind
  list_id?: string | null
  position?: number
  labels?: string[]
  parent_id?: string | null
  reminder_at?: string | null
}

export type TaskUpdateInput = Partial<TaskInput> & { status?: TaskStatus }

export type GoalHorizon = 'week' | 'month' | 'quarter' | 'year'
export type GoalStatus = 'active' | 'done' | 'paused'

export interface Goal {
  id: string
  title: string
  description: string | null
  horizon: GoalHorizon
  status: GoalStatus
  project_id: string | null
  created_at: string
  updated_at: string
}

export interface GoalList {
  items: Goal[]
}

export interface GoalInput {
  title: string
  description?: string | null
  horizon?: GoalHorizon
  status?: GoalStatus
}

export interface CalendarEvent {
  id: string
  title: string
  starts_at: string
  ends_at: string | null
  all_day: boolean
  location: string | null
  note: string | null
  reminder_minutes: number | null
  created_at: string
  updated_at: string
}

export interface EventList {
  items: CalendarEvent[]
}

export interface EventInput {
  title: string
  starts_at: string
  ends_at?: string | null
  all_day?: boolean
  location?: string | null
  note?: string | null
  reminder_minutes?: number | null
}

export interface NoteChecklistItem {
  id: string
  text: string
  done: boolean
}

export interface AssistantNote {
  id: string
  title: string | null
  body: string
  tags: string[]
  kind: 'text' | 'checklist'
  color: string | null
  pinned: boolean
  archived: boolean
  checklist: NoteChecklistItem[] | null
  reminder_at: string | null
  deleted_at: string | null
  created_at: string
  updated_at: string
}

export interface NoteList {
  items: AssistantNote[]
}

export interface NoteInput {
  title?: string | null
  body?: string
  tags?: string[]
  kind?: 'text' | 'checklist'
  color?: string | null
  checklist?: NoteChecklistItem[] | null
  reminder_at?: string | null
  pinned?: boolean
  archived?: boolean
}

export interface AgendaToday {
  date: string
  tasks_today: Task[]
  tasks_overdue: Task[]
  events_today: CalendarEvent[]
}

/** News sources and items (Step 4.5, Э2 news). */
export type NewsSourceKind = 'rss' | 'url' | 'email' | 'telegram'

export interface NewsSource {
  id: string
  kind: string
  name: string
  url: string | null
  topics: string[] | null
  enabled: boolean
  last_fetched_at: string | null
  created_at: string
  updated_at: string
}

export interface NewsSourceList {
  items: NewsSource[]
  total: number
}

export interface NewsSourceInput {
  kind?: NewsSourceKind
  name: string
  url?: string | null
  topics?: string[] | null
  enabled?: boolean
}

export interface NewsItem {
  id: string
  source_id: string | null
  url: string | null
  title: string
  summary: string | null
  published_at: string | null
  topics: string[] | null
  read: boolean
  created_at: string
}

export interface NewsItemList {
  items: NewsItem[]
  total: number
}

export interface NewsDigestSection {
  topic: string
  items: NewsItem[]
}

export interface NewsDigest {
  sections: NewsDigestSection[]
  total: number
}

export interface NewsFetchResult {
  fetched: number
  created: number
  duplicates: number
  errors: string[]
}

/** Problem reports with auto-context (Step 2.11.1). */
export type BugSeverity = 'low' | 'medium' | 'high' | 'critical'
export type BugStatus = 'new' | 'triaged' | 'in_progress' | 'fixed' | 'rejected'

export interface BugReport {
  id: string
  public_id: string
  title: string
  description: string
  steps: string | null
  expected: string | null
  actual: string | null
  severity: BugSeverity | null
  status: BugStatus
  context: Record<string, unknown> | null
  created_at: string
  updated_at: string
  expires_at: string | null
}

export interface BugReportList {
  items: BugReport[]
  total: number
}

export interface BugReportInput {
  title: string
  description: string
  steps?: string | null
  expected?: string | null
  actual?: string | null
  severity?: BugSeverity | null
  context?: Record<string, unknown> | null
  include_logs?: boolean
}

export interface BugReportUpdate {
  status?: BugStatus
  severity?: BugSeverity
}

// --- Automations / scheduled prompts (Stage 7) -------------------------------

/**
 * A prompt the server runs on a schedule and whose answer is written back into
 * the same conversation. Created from the chat header (Stage 7).
 */
export interface ScheduledPrompt {
  id: string
  conversation_id: string
  /** Origin of the prompt: a user-created automation (`user`) or a system one. */
  created_by: string
  title: string
  content: string
  /** Model override; `null` means the conversation/server default. */
  model: string | null
  /** Repeat every N seconds (>= 60); `null` means a one-shot prompt. */
  interval_seconds: number | null
  next_run_at: string
  last_run_at: string | null
  enabled: boolean
  created_at: string
  updated_at: string
}

/** Body of `POST /conversations/{id}/automations`. */
export interface ScheduledPromptCreate {
  title: string
  content: string
  /** ISO 8601 with an offset; the client sends UTC via `Date#toISOString()`. */
  run_at: string
  /** Repeat every N seconds (>= 60); omit/null for a one-shot prompt. */
  interval_seconds?: number | null
  model?: string | null
}

/** Body of `PATCH /automations/{id}`. Omitted fields stay unchanged. */
export interface ScheduledPromptUpdate {
  title?: string
  content?: string
  run_at?: string
  interval_seconds?: number | null
  /** Turn a repeating prompt back into a one-shot. */
  clear_interval?: boolean
  enabled?: boolean
}
