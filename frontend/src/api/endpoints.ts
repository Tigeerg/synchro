import { authFetch, publicRequest, request } from './client'
import { errorFromResponse } from './errors'
import type {
  AdminAuditList,
  PendingToolResolveInput,
  ToolRememberScope,
  AdminAuditQuery,
  AdminPasswordResetRequest,
  AdminPasswordResetResponse,
  AdminSettings,
  AdminSettingsPatch,
  AdminUser,
  AdminUserAccessUpdate,
  AdminUserList,
  ActiveRunState,
  AgentList,
  AgentRun,
  AgentRunCancelResult,
  AgentRunEvent,
  AgentRunsConfig,
  AgentTask,
  AgentTaskList,
  AnalyticsResponse,
  AttachmentList,
  AttachmentRead,
  FileVersionList,
  AuthResponse,
  BranchList,
  BranchRead,
  ConversationContext,
  DiagnosticsHistory,
  DiagnosticsLog,
  DiagnosticsLogService,
  DiagnosticsSnapshot,
  DiagnosticsWorkers,
  Conversation,
  ConversationList,
  ConversationUsage,
  CreateConversationRequest,
  DeviceKeyCreated,
  DeviceKeyList,
  DiagramModel,
  DiagramReplacePayload,
  ExtractedText,
  FlowNoteList,
  ImageModelList,
  ImportReport,
  InviteCreate,
  InviteCreated,
  SSHTestResult,
  ServerConnection,
  ServerConnectionCreateInput,
  ServerConnectionList,
  InviteList,
  InviteRead,
  InviteUpdate,
  LoginRequest,
  MaterialKind,
  MemoryCreateInput,
  MemoryItem,
  MemoryList,
  MessageRefineMode,
  MessageRefineResult,
  Message,
  MessageList,
  MovePreview,
  ModelDiscoveryRequest,
  ModelDiscoveryResult,
  ModelList,
  ModelPreferences,
  OAuthLinkList,
  OAuthProviderId,
  OAuthProviderList,
  PasswordChangeRequest,
  PlatformProvider,
  PlatformProviderCreate,
  PlatformProviderList,
  PlatformProviderUpdate,
  PresetAccess,
  PresetList,
  ProjectCreate,
  ProjectDetail,
  ProjectHooksPayload,
  ProjectHooksResponse,
  ProjectList,
  ProjectUpdate,
  PendingToolAction,
  ProjectMaterial,
  ProjectMaterialContext,
  ProjectMaterials,
  ProjectSuggestion,
  ProjectTeam,
  ProjectTeamMemberUpdate,
  ProjectUsage,
  ProjectWorkspaceConfig,
  ProjectWorkspaceOverview,
  PromoteRequest,
  SuggestionAcceptInput,
  SuggestionCreateInput,
  TeamMember,
  WorkItem,
  WorkItemChangesInput,
  WorkItemCancelResult,
  WorkItemCreateInput,
  WorkItemDetail,
  WorkItemRunResult,
  WorkItemUpdateInput,
  ProviderBillingList,
  ProviderBillingRefreshRequest,
  ProviderBillingSnapshot,
  ProviderProfile,
  ProviderProfileCreate,
  ProviderProfileList,
  ProviderProfileUpdate,
  QuotaList,
  QuotaRead,
  QuotaUpdate,
  RegisterRequest,
  ScheduledPrompt,
  ScheduledPromptCreate,
  SheetViewerData,
  ScheduledPromptUpdate,
  SkillImportPayload,
  SkillList,
  SpeechSttCapabilities,
  SpeechUsage,
  SpeechVoiceList,
  SupportedLocale,
  Tag,
  TagList,
  Tokens,
  ToolPermission,
  ToolPermissionSetInput,
  ToolRunList,
  UpdateConversationRequest,
  UsageSummary,
  User,
  UserPreset,
  UserPresetCreate,
  UserPresetList,
  UserPresetUpdate,
  UserRole,
  UserRoleCreate,
  UserRoleList,
  UserRoleUpdate,
  UserSkill,
  UserSkillCreate,
  UserSkillListResponse,
  UserSkillUpdate,
  WorkspaceFile,
  WorkspaceFileList,
  WorkspaceFileVersion,
  AgendaToday,
  AssistantNote,
  AssistantTaskList,
  CalendarEvent,
  EventInput,
  EventList,
  Goal,
  GoalInput,
  GoalList,
  NoteInput,
  NoteList,
  Task,
  TaskInput,
  TaskList,
  TaskListCollection,
  TaskUpdateInput,
  NewsDigest,
  NewsFetchResult,
  NewsItem,
  NewsItemList,
  NewsSource,
  NewsSourceInput,
  NewsSourceList,
  BugReport,
  BugReportInput,
  BugReportList,
  BugReportUpdate,
  QueueItem,
  TurnAccepted,
} from './types'

export interface ConversationQuery {
  q?: string
  pinned?: boolean
  archived?: boolean
  tagId?: string
  model?: string
  projectId?: string
  unassigned?: boolean
  limit?: number
  offset?: number
}

export interface MessageQuery {
  beforeSequence?: number
  limit?: number
}

function jsonBody(body: unknown): RequestInit {
  return { method: 'POST', body: JSON.stringify(body) }
}

function jsonBodyWith(body: unknown, init: RequestInit): RequestInit {
  return { ...init, body: JSON.stringify(body) }
}

function signalInit(signal?: AbortSignal): RequestInit {
  return signal ? { signal } : {}
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export const authApi = {
  login(payload: LoginRequest): Promise<AuthResponse> {
    return request<AuthResponse>('/auth/login', jsonBody(payload))
  },

  register(payload: RegisterRequest): Promise<AuthResponse> {
    return request<AuthResponse>('/auth/register', jsonBody(payload))
  },

  me(): Promise<User> {
    return request<User>('/auth/me')
  },

  updatePreferences(payload: { locale: SupportedLocale }): Promise<User> {
    return request<User>('/auth/me/preferences', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  /** Update profile fields on `PATCH /auth/profile` (default provider, image model, locale, model preferences). */
  updateProfile(payload: {
    default_provider_profile_id?: string | null
    default_image_model?: string | null
    locale?: SupportedLocale
    model_preferences?: ModelPreferences
  }): Promise<User> {
    return request<User>('/auth/profile', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  /** Change the password and return the new token pair that must replace the current session tokens. */
  changePassword(payload: PasswordChangeRequest): Promise<Tokens> {
    return request<Tokens>('/auth/password', jsonBody(payload))
  },

  logout(): Promise<void> {
    return request<void>('/auth/logout', { method: 'POST' })
  },

  oauthProviders(): Promise<OAuthProviderList> {
    return request<OAuthProviderList>('/auth/oauth/providers')
  },

  oauthStart(
    provider: OAuthProviderId,
    mode: 'login' | 'link',
  ): Promise<{ url: string }> {
    const path = `/auth/oauth/${provider}/start?mode=${mode}`
    // `login` is public (anonymous); `link` requires the current session.
    if (mode === 'link') {
      return request<{ url: string }>(path)
    }
    return publicRequest<{ url: string }>(path)
  },

  oauthLinks(): Promise<OAuthLinkList> {
    return request<OAuthLinkList>('/auth/oauth/links')
  },

  oauthUnlink(provider: OAuthProviderId): Promise<void> {
    return request<void>(`/auth/oauth/${provider}`, { method: 'DELETE' })
  },
}

export const modelsApi = {
  list(providerProfileId?: string, signal?: AbortSignal): Promise<ModelList> {
    const params = new URLSearchParams()
    if (providerProfileId) {
      params.set('provider_profile_id', providerProfileId)
    }
    const suffix = params.toString()
    return request<ModelList>(`/models${suffix ? `?${suffix}` : ''}`, signalInit(signal))
  },
}

/**
 * Catalog of image-capable models with per-image RUB prices (Step 2.2.2).
 * When `providerProfileId` is given, returns that provider profile's discovered
 * image models; absent → the global catalog.
 */
export const imageModelsApi = {
  list(providerProfileId?: string | null, signal?: AbortSignal): Promise<ImageModelList> {
    const params = new URLSearchParams()
    if (providerProfileId) {
      params.set('provider_profile_id', providerProfileId)
    }
    const suffix = params.toString()
    return request<ImageModelList>(`/image-models${suffix ? `?${suffix}` : ''}`, signalInit(signal))
  },
}

export const providerProfilesApi = {
  list(signal?: AbortSignal): Promise<ProviderProfileList> {
    return request<ProviderProfileList>('/provider-profiles', signalInit(signal))
  },

  get(id: string, signal?: AbortSignal): Promise<ProviderProfile> {
    return request<ProviderProfile>(
      `/provider-profiles/${encodeURIComponent(id)}`,
      signalInit(signal),
    )
  },

  create(payload: ProviderProfileCreate): Promise<ProviderProfile> {
    return request<ProviderProfile>('/provider-profiles', jsonBody(payload))
  },

  discoverModels(payload: ModelDiscoveryRequest): Promise<ModelDiscoveryResult> {
    return request<ModelDiscoveryResult>(
      '/provider-profiles/discover-models',
      jsonBody(payload),
    )
  },

  update(id: string, payload: ProviderProfileUpdate): Promise<ProviderProfile> {
    return request<ProviderProfile>(`/provider-profiles/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/provider-profiles/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

export const catalogApi = {
  presets(signal?: AbortSignal): Promise<PresetList> {
    return request<PresetList>('/presets', signalInit(signal))
  },

  agents(signal?: AbortSignal): Promise<AgentList> {
    return request<AgentList>('/agents', signalInit(signal))
  },
}

export const skillsApi = {
  list(signal?: AbortSignal): Promise<SkillList> {
    return request<SkillList>('/skills', signalInit(signal))
  },
}

export const userPresetsApi = {
  list(signal?: AbortSignal): Promise<UserPresetList> {
    return request<UserPresetList>('/user-presets', signalInit(signal))
  },

  get(id: string, signal?: AbortSignal): Promise<UserPreset> {
    return request<UserPreset>(`/user-presets/${encodeURIComponent(id)}`, signalInit(signal))
  },

  create(payload: UserPresetCreate): Promise<UserPreset> {
    return request<UserPreset>('/user-presets', jsonBody(payload))
  },

  update(id: string, payload: UserPresetUpdate): Promise<UserPreset> {
    return request<UserPreset>(`/user-presets/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/user-presets/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

export const userRolesApi = {
  list(signal?: AbortSignal): Promise<UserRoleList> {
    return request<UserRoleList>('/user-roles', signalInit(signal))
  },

  create(payload: UserRoleCreate): Promise<UserRole> {
    return request<UserRole>('/user-roles', jsonBody(payload))
  },

  update(id: string, payload: UserRoleUpdate): Promise<UserRole> {
    return request<UserRole>(`/user-roles/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/user-roles/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

export const userSkillsApi = {
  /** Lists the current user's own skills. Normalises both `{items}` and a plain-array response. */
  async list(signal?: AbortSignal): Promise<UserSkill[]> {
    const data = await request<UserSkillListResponse>('/user-skills', signalInit(signal))
    return Array.isArray(data) ? data : data.items
  },

  get(id: string, signal?: AbortSignal): Promise<UserSkill> {
    return request<UserSkill>(`/user-skills/${encodeURIComponent(id)}`, signalInit(signal))
  },

  create(payload: UserSkillCreate): Promise<UserSkill> {
    return request<UserSkill>('/user-skills', jsonBody(payload))
  },

  update(id: string, payload: UserSkillUpdate): Promise<UserSkill> {
    return request<UserSkill>(`/user-skills/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/user-skills/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  /** Parses a SKILL.md (from pasted text or a GitHub URL) and creates a user skill. */
  importSkill(payload: SkillImportPayload): Promise<UserSkill> {
    return request<UserSkill>('/user-skills/import', jsonBody(payload))
  },

  /** Runs test prompts with the skill vs without it and returns pass-rate metrics. */
  evalSkill(
    id: string,
    payload: {
      cases: import('./types').SkillEvalCase[]
      instruction_body?: string
      resources?: Record<string, string> | null
    },
  ): Promise<import('./types').SkillEvalResult> {
    return request<import('./types').SkillEvalResult>(
      `/user-skills/${encodeURIComponent(id)}/eval`,
      jsonBody(payload),
    )
  },
}

export const projectsApi = {
  list(signal?: AbortSignal): Promise<ProjectList> {
    return request<ProjectList>('/projects', signalInit(signal))
  },

  get(id: string, signal?: AbortSignal): Promise<ProjectDetail> {
    return request<ProjectDetail>(`/projects/${encodeURIComponent(id)}`, signalInit(signal))
  },

  create(payload: ProjectCreate): Promise<ProjectDetail> {
    return request<ProjectDetail>('/projects', jsonBody(payload))
  },

  update(id: string, payload: ProjectUpdate): Promise<ProjectDetail> {
    return request<ProjectDetail>(`/projects/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  /** Aggregate usage of a project over the last `days` (1..365), default 30. */
  usage(projectId: string, days = 30, signal?: AbortSignal): Promise<ProjectUsage> {
    return request<ProjectUsage>(
      `/projects/${encodeURIComponent(projectId)}/usage?days=${days}`,
      signalInit(signal),
    )
  },

  /** Project-scoped tool permissions (Э4.2): active rules only, newest per key. */
  permissions(projectId: string, signal?: AbortSignal): Promise<ToolPermission[]> {
    return request<ToolPermission[]>(
      `/projects/${encodeURIComponent(projectId)}/permissions`,
      signalInit(signal),
    )
  },

  /** Create or replace one permission (upsert by `skill_key` + `resource_pattern`). */
  setPermission(projectId: string, payload: ToolPermissionSetInput): Promise<ToolPermission> {
    return request<ToolPermission>(
      `/projects/${encodeURIComponent(projectId)}/permissions`,
      { method: 'PUT', body: JSON.stringify(payload) },
    )
  },

  /** Project hooks stored in `.synchro/hooks.json` (empty when not configured). */
  hooks(projectId: string, signal?: AbortSignal): Promise<ProjectHooksResponse> {
    return request<ProjectHooksResponse>(
      `/projects/${encodeURIComponent(projectId)}/hooks`,
      signalInit(signal),
    )
  },

  /** Replace project hooks (new version of `.synchro/hooks.json`). */
  setHooks(projectId: string, payload: ProjectHooksPayload): Promise<ProjectHooksResponse> {
    return request<ProjectHooksResponse>(
      `/projects/${encodeURIComponent(projectId)}/hooks`,
      { method: 'PUT', body: JSON.stringify(payload) },
    )
  },

  /** Revoke a permission (204). Omitted `resourcePattern` revokes the wildcard rule. */
  revokePermission(projectId: string, skillKey: string, resourcePattern = ''): Promise<void> {
    const params = new URLSearchParams({ skill_key: skillKey })
    if (resourcePattern) {
      params.set('resource_pattern', resourcePattern)
    }
    return request<void>(
      `/projects/${encodeURIComponent(projectId)}/permissions?${params.toString()}`,
      { method: 'DELETE' },
    )
  },
}

/**
 * Project workspace (Stage A2): plan, materials and team of one project.
 * Gated by `project_workspace_enabled` on the server: while it is off the
 * `/workspace`, `/work-items`, `/team`, `/materials` and `/inbox` routes
 * answer `404`, so callers hide the sections and keep the previous screen.
 */
export const projectWorkspaceApi = {
  /** Always `200`; `enabled` decides whether the workspace tabs are shown. */
  config(projectId: string, signal?: AbortSignal): Promise<ProjectWorkspaceConfig> {
    return request<ProjectWorkspaceConfig>(
      `/projects/${encodeURIComponent(projectId)}/workspace`,
      signalInit(signal),
    )
  },

  overview(projectId: string, signal?: AbortSignal): Promise<ProjectWorkspaceOverview> {
    return request<ProjectWorkspaceOverview>(
      `/projects/${encodeURIComponent(projectId)}/workspace/overview`,
      signalInit(signal),
    )
  },

  listWorkItems(
    projectId: string,
    params: { status?: string; hold?: string } = {},
    signal?: AbortSignal,
  ): Promise<WorkItem[]> {
    return request<WorkItem[]>(
      `/projects/${encodeURIComponent(projectId)}/work-items${queryString(params)}`,
      signalInit(signal),
    )
  },

  createWorkItem(projectId: string, payload: WorkItemCreateInput): Promise<WorkItem> {
    return request<WorkItem>(
      `/projects/${encodeURIComponent(projectId)}/work-items`,
      jsonBody(payload),
    )
  },

  getWorkItem(projectId: string, itemId: string, signal?: AbortSignal): Promise<WorkItemDetail> {
    return request<WorkItemDetail>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}`,
      signalInit(signal),
    )
  },

  updateWorkItem(
    projectId: string,
    itemId: string,
    payload: WorkItemUpdateInput,
  ): Promise<WorkItem> {
    return request<WorkItem>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}`,
      { method: 'PATCH', body: JSON.stringify(payload) },
    )
  },

  deleteWorkItem(projectId: string, itemId: string): Promise<void> {
    return request<void>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}`,
      { method: 'DELETE' },
    )
  },

  /** Owner accepts the result; only this reaches `accepted`. */
  acceptWorkItem(projectId: string, itemId: string): Promise<WorkItem> {
    return request<WorkItem>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}/accept`,
      { method: 'POST' },
    )
  },

  /** Return the item for rework with notes; the history keeps the remarks. */
  requestChanges(
    projectId: string,
    itemId: string,
    payload: WorkItemChangesInput,
  ): Promise<WorkItem> {
    return request<WorkItem>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}/request-changes`,
      jsonBody(payload),
    )
  },

  /**
   * Queue a run for a work item (Stage A3, HTTP 202). Idempotent while a run is
   * active; `422` when the item is not runnable (status/hold/assignee) or when
   * another task already writes the same output material.
   */
  runWorkItem(projectId: string, itemId: string): Promise<WorkItemRunResult> {
    return request<WorkItemRunResult>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}/run`,
      { method: 'POST' },
    )
  },

  /** Cancel the active run of a work item; `cancelled` is false when none was active. */
  cancelWorkItem(projectId: string, itemId: string): Promise<WorkItemCancelResult> {
    return request<WorkItemCancelResult>(
      `/projects/${encodeURIComponent(projectId)}/work-items/${encodeURIComponent(itemId)}/cancel`,
      { method: 'POST' },
    )
  },

  team(projectId: string, signal?: AbortSignal): Promise<ProjectTeam> {
    return request<ProjectTeam>(
      `/projects/${encodeURIComponent(projectId)}/team`,
      signalInit(signal),
    )
  },

  updateTeamMember(projectId: string, agentRef: string, payload: ProjectTeamMemberUpdate): Promise<TeamMember> {
    return request<TeamMember>(
      `/projects/${encodeURIComponent(projectId)}/workspace/team/${encodeURIComponent(agentRef)}`,
      { method: 'PUT', body: JSON.stringify(payload) },
    )
  },

  materials(projectId: string, signal?: AbortSignal): Promise<ProjectMaterials> {
    return request<ProjectMaterials>(
      `/projects/${encodeURIComponent(projectId)}/materials`,
      signalInit(signal),
    )
  },

  /** Re-classify a material into another group (source/working/result/archive). */
  setMaterialKind(
    projectId: string,
    fileId: string,
    kind: MaterialKind,
  ): Promise<ProjectMaterial> {
    return request<ProjectMaterial>(
      `/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(fileId)}`,
      { method: 'PATCH', body: JSON.stringify({ material_kind: kind }) },
    )
  },

  materialContext(
    projectId: string,
    fileId: string,
    signal?: AbortSignal,
  ): Promise<ProjectMaterialContext> {
    return request<ProjectMaterialContext>(
      `/projects/${encodeURIComponent(projectId)}/materials/${encodeURIComponent(fileId)}/context`,
      signalInit(signal),
    )
  },

  listInbox(
    projectId: string,
    status = 'open',
    signal?: AbortSignal,
  ): Promise<ProjectSuggestion[]> {
    const suffix = status ? `?status=${encodeURIComponent(status)}` : ''
    return request<ProjectSuggestion[]>(
      `/projects/${encodeURIComponent(projectId)}/inbox${suffix}`,
      signalInit(signal),
    )
  },

  createSuggestion(projectId: string, payload: SuggestionCreateInput): Promise<ProjectSuggestion> {
    return request<ProjectSuggestion>(
      `/projects/${encodeURIComponent(projectId)}/inbox`,
      jsonBody(payload),
    )
  },

  acceptSuggestion(
    projectId: string,
    suggestionId: string,
    payload: SuggestionAcceptInput = {},
  ): Promise<ProjectSuggestion> {
    return request<ProjectSuggestion>(
      `/projects/${encodeURIComponent(projectId)}/inbox/${encodeURIComponent(suggestionId)}/accept`,
      jsonBody(payload),
    )
  },

  dismissSuggestion(projectId: string, suggestionId: string): Promise<void> {
    return request<void>(
      `/projects/${encodeURIComponent(projectId)}/inbox/${encodeURIComponent(suggestionId)}`,
      { method: 'DELETE' },
    )
  },
}

export const conversationsApi = {
  list(query: ConversationQuery, signal?: AbortSignal): Promise<ConversationList> {
    const params = new URLSearchParams()
    if (query.q?.trim()) {
      params.set('q', query.q.trim())
    }
    if (typeof query.pinned === 'boolean') {
      params.set('pinned', String(query.pinned))
    }
    if (typeof query.archived === 'boolean') {
      params.set('archived', String(query.archived))
    }
    if (query.tagId) {
      params.set('tag_id', query.tagId)
    }
    if (query.model) {
      params.set('model', query.model)
    }
    if (query.projectId) {
      params.set('project_id', query.projectId)
    }
    if (query.unassigned) {
      params.set('unassigned', 'true')
    }
    if (typeof query.limit === 'number') {
      params.set('limit', String(query.limit))
    }
    if (typeof query.offset === 'number') {
      params.set('offset', String(query.offset))
    }
    const suffix = params.toString()
    return request<ConversationList>(`/conversations${suffix ? `?${suffix}` : ''}`, signalInit(signal))
  },

  get(id: string, signal?: AbortSignal): Promise<Conversation> {
    return request<Conversation>(`/conversations/${encodeURIComponent(id)}`, signalInit(signal))
  },

  usage(id: string, signal?: AbortSignal): Promise<ConversationUsage> {
    return request<ConversationUsage>(
      `/conversations/${encodeURIComponent(id)}/usage`,
      signalInit(signal),
    )
  },

  /** Context-window fill of the open chat (owner-scoped; 404 for other users). */
  context(id: string, signal?: AbortSignal): Promise<ConversationContext> {
    return request<ConversationContext>(
      `/conversations/${encodeURIComponent(id)}/context`,
      signalInit(signal),
    )
  },

  create(payload: CreateConversationRequest): Promise<Conversation> {
    return request<Conversation>('/conversations', jsonBody(payload))
  },

  update(id: string, payload: UpdateConversationRequest): Promise<Conversation> {
    return request<Conversation>(`/conversations/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  /** Files the server would move when attaching this chat to a project (B1-UI). */
  movePreview(id: string, projectId: string, signal?: AbortSignal): Promise<MovePreview> {
    return request<MovePreview>(
      `/conversations/${encodeURIComponent(id)}/move-preview?project_id=${encodeURIComponent(projectId)}`,
      signalInit(signal),
    )
  },

  remove(id: string): Promise<void> {
    return request<void>(`/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  putSummary(id: string, summary: string | null): Promise<Conversation> {
    return request<Conversation>(`/conversations/${encodeURIComponent(id)}/summary`, {
      method: 'PUT',
      body: JSON.stringify({ summary }),
    })
  },

  /** Compress a conversation's history on the server and return the refreshed conversation with a new summary. */
  compress(id: string): Promise<Conversation> {
    return request<Conversation>(
      `/conversations/${encodeURIComponent(id)}/compress`,
      { method: 'POST' },
    )
  },

  attachTag(id: string, tagId: string): Promise<Conversation> {
    return request<Conversation>(
      `/conversations/${encodeURIComponent(id)}/tags/${encodeURIComponent(tagId)}`,
      { method: 'PUT' },
    )
  },

  detachTag(id: string, tagId: string): Promise<Conversation> {
    return request<Conversation>(
      `/conversations/${encodeURIComponent(id)}/tags/${encodeURIComponent(tagId)}`,
      { method: 'DELETE' },
    )
  },

  messages(id: string, query: MessageQuery = {}, signal?: AbortSignal): Promise<MessageList> {
    const params = new URLSearchParams()
    if (typeof query.beforeSequence === 'number') {
      params.set('before_sequence', String(query.beforeSequence))
    }
    if (typeof query.limit === 'number') {
      params.set('limit', String(query.limit))
    }
    const suffix = params.toString()
    return request<MessageList>(
      `/conversations/${encodeURIComponent(id)}/messages${suffix ? `?${suffix}` : ''}`,
      signalInit(signal),
    )
  },

  /** Check with the critic or rewrite one finished assistant message. */
  refineMessage(
    conversationId: string,
    messageId: string,
    mode: MessageRefineMode,
  ): Promise<MessageRefineResult> {
    return request<MessageRefineResult>(
      `/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/refine`,
      jsonBody({ mode }),
    )
  },

  toolRuns(id: string, signal?: AbortSignal): Promise<ToolRunList> {
    return request<ToolRunList>(
      `/conversations/${encodeURIComponent(id)}/tool-runs`,
      signalInit(signal),
    )
  },
}

export interface ClassifyMessageResult {
  intent: 'continue' | 'branch'
  branch_title: string | null
  confidence: number
}

export async function classifyIncomingMessage(
  conversationId: string,
  message: string,
  currentTask: string,
  signal?: AbortSignal,
): Promise<ClassifyMessageResult> {
  return request<ClassifyMessageResult>(
    `/conversations/${encodeURIComponent(conversationId)}/classify-message`,
    {
      method: 'POST',
      body: JSON.stringify({ message, current_task: currentTask }),
      signal,
    },
  )
}

export async function listPendingTools(
  conversationId: string,
  status?: string,
  signal?: AbortSignal,
): Promise<PendingToolAction[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const data = await request<{ items: PendingToolAction[] }>(
    `/conversations/${encodeURIComponent(conversationId)}/pending-tools${query}`,
    { signal },
  )
  return data.items
}

export async function getPendingTool(
  conversationId: string,
  pendingToolId: string,
  signal?: AbortSignal,
): Promise<PendingToolAction> {
  return request<PendingToolAction>(
    `/conversations/${encodeURIComponent(conversationId)}/pending-tools/${encodeURIComponent(pendingToolId)}`,
    { signal },
  )
}

export async function resolvePendingTool(
  conversationId: string,
  pendingToolId: string,
  approve: boolean,
  options?: { remember?: ToolRememberScope; arguments?: Record<string, unknown> },
  signal?: AbortSignal,
): Promise<PendingToolAction> {
  const body: PendingToolResolveInput = {
    approve,
    ...(options?.remember ? { remember: options.remember } : {}),
    ...(options?.arguments ? { arguments: options.arguments } : {}),
  }
  return request<PendingToolAction>(
    `/conversations/${encodeURIComponent(conversationId)}/pending-tools/${encodeURIComponent(pendingToolId)}/resolve`,
    {
      method: 'POST',
      body: JSON.stringify(body),
      signal,
    },
  )
}

export const branchesApi = {
  list(conversationId: string, signal?: AbortSignal): Promise<BranchList> {
    return request<BranchList>(
      `/conversations/${encodeURIComponent(conversationId)}/branches`,
      signalInit(signal),
    )
  },

  create(conversationId: string, parentMessageId: string): Promise<BranchRead> {
    return request<BranchRead>(
      `/conversations/${encodeURIComponent(conversationId)}/branches`,
      jsonBody({ parent_message_id: parentMessageId }),
    )
  },

  remove(branchId: string): Promise<void> {
    return request<void>(`/branches/${encodeURIComponent(branchId)}`, { method: 'DELETE' })
  },

  messages(branchId: string, signal?: AbortSignal): Promise<MessageList> {
    return request<MessageList>(
      `/branches/${encodeURIComponent(branchId)}/messages`,
      signalInit(signal),
    )
  },

  merge(branchId: string, content: string): Promise<Message> {
    return request<Message>(
      `/branches/${encodeURIComponent(branchId)}/merge`,
      jsonBody({ content }),
    )
  },

  /**
   * Accept a message into a branch durably (HTTP 202). `404` means the durable
   * queue is off for the server/branch; `422`/`405` mark unsupported input, so
   * the caller silently falls back to the interactive branch stream.
   */
  enqueueTurn(
    branchId: string,
    payload: { content: string; model?: string; attachment_ids?: string[] },
    idempotencyKey: string,
  ): Promise<TurnAccepted> {
    return request<TurnAccepted>(`/branches/${encodeURIComponent(branchId)}/turns`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify(payload),
    })
  },
}

/** Build `?offset=&limit=` for the paginated text endpoints (P1.3). */
function textPageQuery(params?: { offset?: number; limit?: number }): string {
  if (!params) {
    return ''
  }
  const search = new URLSearchParams()
  if (params.offset !== undefined) {
    search.set('offset', String(params.offset))
  }
  if (params.limit !== undefined) {
    search.set('limit', String(params.limit))
  }
  const query = search.toString()
  return query ? `?${query}` : ''
}

export const attachmentsApi = {
  list(conversationId: string, signal?: AbortSignal): Promise<AttachmentList> {
    return request<AttachmentList>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments`,
      signalInit(signal),
    )
  },

  files(conversationId: string, signal?: AbortSignal): Promise<WorkspaceFileList> {
    return request<WorkspaceFileList>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/files`,
      signalInit(signal),
    )
  },

  /** Download an attached file's bytes (works for chats with or without a project). */
  async download(
    conversationId: string,
    attachmentId: string,
    signal?: AbortSignal,
  ): Promise<Blob> {
    const response = await authFetch(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/download`,
      signalInit(signal),
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  /** Server-side SVG → PNG/PDF export (BUG-022): returns the rendered blob. */
  async exportImage(
    conversationId: string,
    attachmentId: string,
    format: 'png' | 'pdf',
    signal?: AbortSignal,
  ): Promise<Blob> {
    const response = await authFetch(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/export?fmt=${format}`,
      signalInit(signal),
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  /** The anonymised extracted text the model sees for an attached file (paged). */
  text(
    conversationId: string,
    attachmentId: string,
    params?: { offset?: number; limit?: number },
    signal?: AbortSignal,
  ): Promise<ExtractedText> {
    return request<ExtractedText>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/text${textPageQuery(params)}`,
      signalInit(signal),
    )
  },

  /** Structured spreadsheet view for XLSX/CSV (Step 3.5.1 T1). */
  sheet(
    conversationId: string,
    attachmentId: string,
    signal?: AbortSignal,
  ): Promise<SheetViewerData> {
    return request<SheetViewerData>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/sheet`,
      signalInit(signal),
    )
  },

  /** Rename a chat/project file (keeps it in its folder). */
  renameFile(
    conversationId: string,
    fileId: string,
    name: string,
    signal?: AbortSignal,
  ): Promise<{ path: string }> {
    return request<{ path: string }>(
      `/conversations/${encodeURIComponent(conversationId)}/files/${encodeURIComponent(fileId)}`,
      { method: 'PATCH', body: JSON.stringify({ name }), signal },
    )
  },

  /** Rename a chat/project folder (moves its files). */
  renameFolder(conversationId: string, oldName: string, newName: string, signal?: AbortSignal): Promise<void> {
    return request<void>(
      `/conversations/${encodeURIComponent(conversationId)}/folders`,
      { method: 'PATCH', body: JSON.stringify({ old: oldName, new: newName }), signal },
    )
  },

  /** Move a chat/project file into a folder ('' or null = root). */
  async moveFile(
    conversationId: string,
    fileId: string,
    folder: string | null,
    signal?: AbortSignal,
  ): Promise<{ path: string }> {
    return request<{ path: string }>(
      `/conversations/${encodeURIComponent(conversationId)}/files/${encodeURIComponent(fileId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ folder: folder ?? '' }),
        signal,
      },
    )
  },

  /** Create an (implicit) folder for this chat's files. */
  createFolder(
    conversationId: string,
    folder: string,
    signal?: AbortSignal,
  ): Promise<{ folder: string }> {
    return request<{ folder: string }>(
      `/conversations/${encodeURIComponent(conversationId)}/folders`,
      {
        method: 'POST',
        body: JSON.stringify({ folder }),
        signal,
      },
    )
  },

  /** Persist a manual display order (drag-and-drop) for this chat's files. */
  reorderFiles(conversationId: string, orderedIds: string[], signal?: AbortSignal): Promise<void> {
    return request<void>(
      `/conversations/${encodeURIComponent(conversationId)}/files/reorder`,
      { method: 'POST', body: JSON.stringify({ ordered_ids: orderedIds }), signal },
    )
  },

  /** Delete a single chat/project file (destructive). */
  deleteFile(conversationId: string, fileId: string, signal?: AbortSignal): Promise<void> {
    return request<void>(
      `/conversations/${encodeURIComponent(conversationId)}/files/${encodeURIComponent(fileId)}`,
      { method: 'DELETE', signal },
    )
  },

  /** Delete a folder and every file inside it (destructive). */
  deleteFolder(
    conversationId: string,
    folder: string,
    signal?: AbortSignal,
  ): Promise<void> {
    return request<void>(
      `/conversations/${encodeURIComponent(conversationId)}/folders?folder=${encodeURIComponent(folder)}`,
      { method: 'DELETE', signal },
    )
  },

  /** Checkpointed versions of generated files in this chat (rollback). */
  versions(conversationId: string, signal?: AbortSignal): Promise<FileVersionList> {
    return request<FileVersionList>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/versions`,
      signalInit(signal),
    )
  },

  /** Restore a checkpointed version as a new attachment in this chat. */
  restoreVersion(conversationId: string, versionId: string): Promise<AttachmentRead> {
    return request<AttachmentRead>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/versions/${encodeURIComponent(versionId)}/restore`,
      { method: 'POST' },
    )
  },

  attach(conversationId: string, fileId: string): Promise<AttachmentRead> {
    return request<AttachmentRead>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments`,
      { method: 'POST', body: JSON.stringify({ file_id: fileId }) },
    )
  },

  remove(conversationId: string, attachmentId: string): Promise<void> {
    return request<void>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}`,
      { method: 'DELETE' },
    )
  },

  async upload(conversationId: string, file: File): Promise<AttachmentRead> {
    // multipart/form-data: the browser sets the boundary, so do not set Content-Type.
    const form = new FormData()
    form.append('file', file)
    const response = await authFetch(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/upload`,
      { method: 'POST', body: form },
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as AttachmentRead
  },

  retryExtract(conversationId: string, attachmentId: string): Promise<AttachmentRead> {
    return request<AttachmentRead>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/retry-extract`,
      { method: 'POST' },
    )
  },
}

/**
 * Canonical diagram round-trip (D2/D3): the server owns the `.drawio` source,
 * regenerates an SVG fresh from the model and accepts `.drawio` edits back.
 * Every path is scoped to one chat attachment.
 */
export const diagramApi = {
  /** The canonical model; 404 when the attachment has no diagram model. */
  model(conversationId: string, attachmentId: string, signal?: AbortSignal): Promise<DiagramModel> {
    return request<DiagramModel>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/diagram`,
      signalInit(signal),
    )
  },

  /** SVG freshly regenerated from the canonical model (image/svg+xml). */
  async svg(conversationId: string, attachmentId: string, signal?: AbortSignal): Promise<string> {
    const response = await authFetch(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/diagram/svg`,
      signalInit(signal),
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return response.text()
  },

  /** The editable `.drawio` source (application/vnd.jgraph.mxfile). */
  async drawio(conversationId: string, attachmentId: string, signal?: AbortSignal): Promise<Blob> {
    const response = await authFetch(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/diagram/drawio`,
      signalInit(signal),
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return response.blob()
  },

  /** Replace the diagram from `.drawio` source or a canonical model; returns it. */
  replace(
    conversationId: string,
    attachmentId: string,
    payload: DiagramReplacePayload,
  ): Promise<DiagramModel> {
    return request<DiagramModel>(
      `/conversations/${encodeURIComponent(conversationId)}/attachments/${encodeURIComponent(attachmentId)}/diagram/replace`,
      jsonBody(payload),
    )
  },
}

export const flowApi = {
  get(signal?: AbortSignal): Promise<Conversation> {
    return request<Conversation>('/flow', signalInit(signal))
  },

  reset(): Promise<Conversation> {
    return request<Conversation>('/flow/reset', { method: 'POST' })
  },

  listNotes(conversationId: string, signal?: AbortSignal): Promise<FlowNoteList> {
    return request<FlowNoteList>(
      `/conversations/${encodeURIComponent(conversationId)}/flow-notes`,
      signalInit(signal),
    )
  },

  removeNote(noteId: string): Promise<void> {
    return request<void>(`/flow-notes/${encodeURIComponent(noteId)}`, { method: 'DELETE' })
  },

  promote(conversationId: string, payload: PromoteRequest): Promise<Conversation> {
    return request<Conversation>(
      `/conversations/${encodeURIComponent(conversationId)}/promote`,
      jsonBody(payload),
    )
  },
}

export const tagsApi = {
  list(signal?: AbortSignal): Promise<TagList> {
    return request<TagList>('/tags', signalInit(signal))
  },

  create(name: string, color?: string): Promise<Tag> {
    return request<Tag>('/tags', jsonBody(color ? { name, color } : { name }))
  },

  update(id: string, payload: { name?: string; color?: string }): Promise<Tag> {
    return request<Tag>(`/tags/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/tags/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

export const usageApi = {
  summary(signal?: AbortSignal): Promise<UsageSummary> {
    return request<UsageSummary>('/usage/summary', signalInit(signal))
  },
}

export const speechApi = {
  /** List the server-side neural (Piper) voices for TTS. */
  voices(signal?: AbortSignal): Promise<SpeechVoiceList> {
    return request<SpeechVoiceList>('/speech/voices', signalInit(signal))
  },

  /**
   * Synthesize `text` with the given (optional) server voice; returns a WAV Blob.
   * `speed` (0.1–3.0) is passed to the server engine (Yandex SpeechKit); it has no
   * effect on the per-browser `rate`/`pitch` which are applied locally.
   */
  async tts(text: string, voice?: string, signal?: AbortSignal, speed?: number): Promise<Blob> {
    const body: { text: string; voice?: string; speed?: number } = { text }
    if (voice) {
      body.voice = voice
    }
    if (speed !== undefined) {
      body.speed = speed
    }
    const response = await authFetch('/speech/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      ...(signal ? { signal } : {}),
    })
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  /** Metered server-side TTS spend (characters and RUB) for the current user. */
  usage(signal?: AbortSignal): Promise<SpeechUsage> {
    return request<SpeechUsage>('/speech/usage', signalInit(signal))
  },

  /** Whether the server can transcribe audio (fallback for browsers without STT). */
  sttCapabilities(signal?: AbortSignal): Promise<SpeechSttCapabilities> {
    return request<SpeechSttCapabilities>('/speech/stt', signalInit(signal))
  },

  /** Transcribe raw 16-bit mono PCM; returns the recognized text. */
  async stt(pcm: Int16Array, sampleRate = 16000, signal?: AbortSignal): Promise<string> {
    const body = (pcm.buffer as ArrayBuffer).slice(
      pcm.byteOffset,
      pcm.byteOffset + pcm.byteLength,
    )
    const response = await authFetch(`/speech/stt?sample_rate=${sampleRate}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body,
      ...(signal ? { signal } : {}),
    })
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    const data = (await response.json()) as { text?: string }
    return data.text ?? ''
  },
}

export const workspaceApi = {
  list(projectId: string, signal?: AbortSignal): Promise<WorkspaceFileList> {
    return request<WorkspaceFileList>(
      `/projects/${encodeURIComponent(projectId)}/files`,
      signalInit(signal),
    )
  },

  async upload(projectId: string, file: File, path?: string): Promise<WorkspaceFile> {
    // multipart/form-data: the browser sets the boundary, so we must not set Content-Type.
    const form = new FormData()
    form.append('file', file)
    const folder = path?.trim()
    if (folder) {
      form.append('path', folder)
    }
    const response = await authFetch(`/projects/${encodeURIComponent(projectId)}/files`, {
      method: 'POST',
      body: form,
    })
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as WorkspaceFile
  },

  /** Explicitly replace a file with a new version (the old version stays in history). */
  async replaceFile(projectId: string, fileId: string, file: File): Promise<WorkspaceFile> {
    // multipart/form-data: the browser sets the boundary, so we must not set Content-Type.
    const form = new FormData()
    form.append('file', file)
    const response = await authFetch(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/replace`,
      { method: 'POST', body: form },
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as WorkspaceFile
  },

  /** Version history of a project file (newest first; works from any id in the group). */
  fileVersions(
    projectId: string,
    fileId: string,
    signal?: AbortSignal,
  ): Promise<{ items: WorkspaceFileVersion[]; total: number }> {
    return request<{ items: WorkspaceFileVersion[]; total: number }>(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/versions`,
      signalInit(signal),
    )
  },

  async download(projectId: string, fileId: string, signal?: AbortSignal): Promise<Blob> {
    const response = await authFetch(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}`,
      signal ? { signal } : {},
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  remove(projectId: string, fileId: string): Promise<void> {
    return request<void>(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}`,
      { method: 'DELETE' },
    )
  },

  /** Move a file to another folder ('' = root) and/or rename it. */
  updateFile(
    projectId: string,
    fileId: string,
    changes: { folder?: string | null; name?: string },
    signal?: AbortSignal,
  ): Promise<WorkspaceFile> {
    const body: { folder?: string; name?: string } = {}
    if (changes.folder !== undefined && changes.folder !== null) {
      body.folder = changes.folder
    }
    if (changes.name !== undefined) {
      body.name = changes.name
    }
    return request<WorkspaceFile>(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}`,
      { method: 'PATCH', body: JSON.stringify(body), signal },
    )
  },

  /** Create an empty folder (stored as a hidden marker). */
  createFolder(projectId: string, folder: string, signal?: AbortSignal): Promise<{ folder: string }> {
    return request<{ folder: string }>(
      `/projects/${encodeURIComponent(projectId)}/folders`,
      { method: 'POST', body: JSON.stringify({ folder }), signal },
    )
  },

  /** Rename or move a folder together with everything inside it. */
  updateFolder(
    projectId: string,
    oldPath: string,
    newPath: string,
    signal?: AbortSignal,
  ): Promise<void> {
    return request<void>(`/projects/${encodeURIComponent(projectId)}/folders`, {
      method: 'PATCH',
      body: JSON.stringify({ old: oldPath, new: newPath }),
      signal,
    })
  },

  /** Delete a folder and every file inside it (the UI warns first). */
  removeFolder(projectId: string, folder: string, signal?: AbortSignal): Promise<void> {
    return request<void>(
      `/projects/${encodeURIComponent(projectId)}/folders?folder=${encodeURIComponent(folder)}`,
      { method: 'DELETE', signal },
    )
  },

  async extract(projectId: string, fileId: string): Promise<{ status: string }> {
    const response = await authFetch(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/extract`,
      { method: 'POST' },
    )
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as { status: string }
  },

  extractedText(
    projectId: string,
    fileId: string,
    params?: { offset?: number; limit?: number },
    signal?: AbortSignal,
  ): Promise<ExtractedText> {
    return request<ExtractedText>(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/text${textPageQuery(params)}`,
      signalInit(signal),
    )
  },

  /** Structured spreadsheet view for XLSX/CSV project files (Step 3.5.1 T1). */
  sheet(projectId: string, fileId: string, signal?: AbortSignal): Promise<SheetViewerData> {
    return request<SheetViewerData>(
      `/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/sheet`,
      signalInit(signal),
    )
  },
}

/** Build a query string, skipping empty values. */
function queryString(params: object): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params) as Array<
    [string, string | number | boolean | null | undefined]
  >) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value))
    }
  }
  const query = search.toString()
  return query ? `?${query}` : ''
}

export interface TaskQuery {
  status?: string
  category?: string
  due_from?: string
  due_to?: string
  q?: string
  list_id?: string
  limit?: number
  offset?: number
}

/** Personal assistant (Step 4.5.1): tasks, goals, events, notes, agenda. */
export const assistantApi = {
  agendaToday(signal?: AbortSignal): Promise<AgendaToday> {
    return request<AgendaToday>('/agenda/today', signalInit(signal))
  },

  tasks: {
    list(params: TaskQuery = {}, signal?: AbortSignal): Promise<TaskList> {
      return request<TaskList>(`/tasks${queryString(params)}`, signalInit(signal))
    },    create(input: TaskInput): Promise<Task> {
      return request<Task>('/tasks', jsonBody(input))
    },
    update(id: string, input: TaskUpdateInput): Promise<Task> {
      return request<Task>(`/tasks/${encodeURIComponent(id)}`, jsonBodyWith(input, { method: 'PATCH' }))
    },
    complete(id: string): Promise<Task> {
      return request<Task>(`/tasks/${encodeURIComponent(id)}/complete`, { method: 'POST' })
    },
    remove(id: string): Promise<void> {
      return request<void>(`/tasks/${encodeURIComponent(id)}`, { method: 'DELETE' })
    },
  },

  taskLists: {
    list(signal?: AbortSignal): Promise<TaskListCollection> {
      return request<TaskListCollection>('/task-lists', signalInit(signal))
    },
    create(input: { title: string; description?: string | null }): Promise<AssistantTaskList> {
      return request<AssistantTaskList>('/task-lists', jsonBody(input))
    },
    remove(id: string): Promise<void> {
      return request<void>(`/task-lists/${encodeURIComponent(id)}`, { method: 'DELETE' })
    },
  },

  goals: {
    list(params: { status?: string; horizon?: string } = {}, signal?: AbortSignal): Promise<GoalList> {
      return request<GoalList>(`/goals${queryString(params)}`, signalInit(signal))
    },
    create(input: GoalInput): Promise<Goal> {
      return request<Goal>('/goals', jsonBody(input))
    },
    remove(id: string): Promise<void> {
      return request<void>(`/goals/${encodeURIComponent(id)}`, { method: 'DELETE' })
    },
  },

  events: {
    list(
      params: { from?: string; to?: string } = {},
      signal?: AbortSignal,
    ): Promise<EventList> {
      return request<EventList>(`/events${queryString(params)}`, signalInit(signal))
    },
    create(input: EventInput): Promise<CalendarEvent> {
      return request<CalendarEvent>('/events', jsonBody(input))
    },
  },

  notes: {
    list(
      params: { q?: string; tag?: string; archived?: boolean; trashed?: boolean } = {},
      signal?: AbortSignal,
    ): Promise<NoteList> {
      return request<NoteList>(`/notes${queryString(params)}`, signalInit(signal))
    },
    restore(id: string): Promise<AssistantNote> {
      return request<AssistantNote>(`/notes/${encodeURIComponent(id)}/restore`, {
        method: 'POST',
      })
    },
    create(input: NoteInput): Promise<AssistantNote> {
      return request<AssistantNote>('/notes', jsonBody(input))
    },
    update(id: string, input: Partial<NoteInput>): Promise<AssistantNote> {
      return request<AssistantNote>(
        `/notes/${encodeURIComponent(id)}`,
        jsonBodyWith(input, { method: 'PATCH' }),
      )
    },
    remove(id: string): Promise<void> {
      return request<void>(`/notes/${encodeURIComponent(id)}`, { method: 'DELETE' })
    },
  },
}

/** News sources, items, digest and manual fetch (Step 4.5, Э2 news). */
export const newsApi = {
  sources: {
    list(signal?: AbortSignal): Promise<NewsSourceList> {
      return request<NewsSourceList>('/news/sources', signalInit(signal))
    },
    create(input: NewsSourceInput): Promise<NewsSource> {
      return request<NewsSource>('/news/sources', jsonBody(input))
    },
    remove(id: string): Promise<void> {
      return request<void>(`/news/sources/${encodeURIComponent(id)}`, { method: 'DELETE' })
    },
  },
  items: {
    list(
      params: { topic?: string; unread_only?: boolean; source_id?: string; limit?: number } = {},
      signal?: AbortSignal,
    ): Promise<NewsItemList> {
      return request<NewsItemList>(`/news/items${queryString(params)}`, signalInit(signal))
    },
    markRead(id: string, read: boolean): Promise<NewsItem> {
      return request<NewsItem>(`/news/items/${encodeURIComponent(id)}`, {
        method: 'PATCH',
        body: JSON.stringify({ read }),
      })
    },
  },
  digest(params: { topics?: string; limit?: number } = {}): Promise<NewsDigest> {
    return request<NewsDigest>(`/news/digest${queryString(params)}`)
  },
  fetch(): Promise<NewsFetchResult> {
    return request<NewsFetchResult>('/news/fetch', { method: 'POST' })
  },
}

/** Problem reports with auto-context (Step 2.11.1). */
export const bugReportsApi = {
  create(input: BugReportInput): Promise<BugReport> {
    return request<BugReport>('/bug-reports', jsonBody(input))
  },
  /** The current user's own reports (newest first). */
  listMine(signal?: AbortSignal): Promise<BugReportList> {
    return request<BugReportList>('/bug-reports', signalInit(signal))
  },
  async uploadScreenshot(id: string, file: File | Blob, filename = 'screenshot.png'): Promise<BugReport> {
    // multipart/form-data: the browser sets the boundary, so no Content-Type header.
    const form = new FormData()
    form.append('file', file, filename)
    const response = await authFetch(`/bug-reports/${encodeURIComponent(id)}/files`, {
      method: 'POST',
      body: form,
    })
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as BugReport
  },
  admin: {
    list(
      params: { status?: string; severity?: string; limit?: number } = {},
      signal?: AbortSignal,
    ): Promise<BugReportList> {
      return request<BugReportList>(
        `/admin/bug-reports${queryString(params)}`,
        signalInit(signal),
      )
    },
    update(id: string, input: BugReportUpdate): Promise<BugReport> {
      return request<BugReport>(
        `/admin/bug-reports/${encodeURIComponent(id)}`,
        jsonBodyWith(input, { method: 'PATCH' }),
      )
    },
    async exportZip(params: { status?: string; severity?: string } = {}): Promise<Blob> {
      const response = await authFetch(`/admin/bug-reports/export${queryString(params)}`)
      if (!response.ok) {
        throw await errorFromResponse(response)
      }
      return await response.blob()
    },
  },
}

/**
 * Scheduled prompts / automations (Stage 7). Off by default: every endpoint
 * answers `404` until the server enables `automation_enabled` + the durable
 * queue, so callers must treat a `404` as «feature unavailable» and hide softly.
 */
export const automationsApi = {
  /** Every automation of the current user, optionally filtered by chat. */
  list(conversationId?: string, signal?: AbortSignal): Promise<ScheduledPrompt[]> {
    const suffix = conversationId
      ? `?conversation_id=${encodeURIComponent(conversationId)}`
      : ''
    return request<ScheduledPrompt[]>(`/automations${suffix}`, signalInit(signal))
  },

  /** Automations attached to one chat (404 when the feature is disabled). */
  listForConversation(conversationId: string, signal?: AbortSignal): Promise<ScheduledPrompt[]> {
    return request<ScheduledPrompt[]>(
      `/conversations/${encodeURIComponent(conversationId)}/automations`,
      signalInit(signal),
    )
  },

  create(conversationId: string, payload: ScheduledPromptCreate): Promise<ScheduledPrompt> {
    return request<ScheduledPrompt>(
      `/conversations/${encodeURIComponent(conversationId)}/automations`,
      jsonBody(payload),
    )
  },

  update(id: string, payload: ScheduledPromptUpdate): Promise<ScheduledPrompt> {
    return request<ScheduledPrompt>(`/automations/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/automations/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

export const devicesApi = {
  list(signal?: AbortSignal): Promise<DeviceKeyList> {
    return request<DeviceKeyList>('/devices', signalInit(signal))
  },

  create(name: string): Promise<DeviceKeyCreated> {
    return request<DeviceKeyCreated>('/devices', jsonBody({ name }))
  },

  revoke(id: string): Promise<void> {
    return request<void>(`/devices/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

/** Explicit, rollbackable agent tuning from recent traces (answer / skills). */
export const agentTuningApi = {
  state(signal?: AbortSignal): Promise<import('./types').AgentTuningState> {
    return request<import('./types').AgentTuningState>('/agent/tuning', signalInit(signal))
  },
  analyze(kind: import('./types').TuningKind): Promise<import('./types').AgentTuningProposal> {
    return request<import('./types').AgentTuningProposal>(
      '/agent/tuning/analyze',
      jsonBody({ kind }),
    )
  },
  apply(payload: {
    kind: import('./types').TuningKind
    instructions: string
    summary?: string | null
  }): Promise<import('./types').AgentTuningItem> {
    return request<import('./types').AgentTuningItem>(
      '/agent/tuning/apply',
      jsonBody(payload),
    )
  },
  rollback(kind: import('./types').TuningKind): Promise<void> {
    return request<void>(`/agent/tuning/${encodeURIComponent(kind)}`, { method: 'DELETE' })
  },
}

/** Durable user/project memories shared across chats (2.7.26). */
export const memoriesApi = {
  list(signal?: AbortSignal): Promise<MemoryList> {
    return request<MemoryList>('/memories', signalInit(signal))
  },
  create(payload: MemoryCreateInput): Promise<MemoryItem> {
    return request<MemoryItem>('/memories', jsonBody(payload))
  },
  update(
    id: string,
    payload: { content?: string; kind?: MemoryCreateInput['kind'] },
  ): Promise<MemoryItem> {
    return request<MemoryItem>(`/memories/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
  remove(id: string): Promise<void> {
    return request<void>(`/memories/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
}

/** Secret guard: detect passwords/keys in chat input without echoing them. */
export const secretsApi = {
  scan(content: string, signal?: AbortSignal): Promise<{ findings: import('./types').SecretFinding[] }> {
    return request<{ findings: import('./types').SecretFinding[] }>(
      '/secrets/scan',
      { ...jsonBody({ content }), ...signalInit(signal) },
    )
  },
}

/** SSH connection profiles (Step 3.7): secrets go in, never come back out. */
export const serverConnectionsApi = {
  list(signal?: AbortSignal): Promise<ServerConnectionList> {
    return request<ServerConnectionList>('/server-connections', signalInit(signal))
  },

  create(payload: ServerConnectionCreateInput): Promise<ServerConnection> {
    return request<ServerConnection>('/server-connections', jsonBody(payload))
  },

  update(id: string, payload: Partial<ServerConnectionCreateInput>): Promise<ServerConnection> {
    return request<ServerConnection>(`/server-connections/${encodeURIComponent(id)}`, {
      ...jsonBody(payload),
      method: 'PATCH',
    })
  },

  remove(id: string): Promise<void> {
    return request<void>(`/server-connections/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  test(id: string): Promise<SSHTestResult> {
    return request<SSHTestResult>(`/server-connections/${encodeURIComponent(id)}/test`, {
      method: 'POST',
    })
  },
}

export interface CreateAgentTaskRequest {
  device_id: string
  argv: string[]
  cwd?: string | null
  timeout_seconds?: number
}

export const agentApi = {
  createTask(payload: CreateAgentTaskRequest): Promise<AgentTask> {
    return request<AgentTask>('/agent/tasks', jsonBody(payload))
  },

  listTasks(deviceId: string, limit = 50, signal?: AbortSignal): Promise<AgentTaskList> {
    const params = new URLSearchParams({ device_id: deviceId, limit: String(limit) })
    return request<AgentTaskList>(`/agent/tasks?${params.toString()}`, signalInit(signal))
  },

  getTask(id: string, signal?: AbortSignal): Promise<AgentTask> {
    return request<AgentTask>(`/agent/tasks/${encodeURIComponent(id)}`, signalInit(signal))
  },

  cancelTask(id: string): Promise<AgentTask> {
    return request<AgentTask>(`/agent/tasks/${encodeURIComponent(id)}/cancel`, { method: 'POST' })
  },
}

/**
 * Durable turn queue and run synchronization (Stage 3.2). Off by default: with
 * `queue_enabled === false` these endpoints return 404 and the client keeps the
 * interactive stream. The DB is the source of truth, so the run resource and its
 * ordered events are enough to recover a client that missed a live event.
 */
export const agentRunsApi = {
  /** Whether the durable queue / journal are enabled for this server. */
  config(signal?: AbortSignal): Promise<AgentRunsConfig> {
    return request<AgentRunsConfig>('/agent-runs/config', signalInit(signal))
  },

  /** Accept a message durably. The same `idempotencyKey` never creates a second task. */
  enqueueTurn(
    conversationId: string,
    payload: { content: string; model?: string; attachment_ids?: string[] },
    idempotencyKey: string,
  ): Promise<TurnAccepted> {
    return request<TurnAccepted>(
      `/conversations/${encodeURIComponent(conversationId)}/turns`,
      {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify(payload),
      },
    )
  },

  /** The current queue of a chat (owner-scoped, newest first). */
  listTurns(conversationId: string, signal?: AbortSignal): Promise<QueueItem[]> {
    return request<QueueItem[]>(
      `/conversations/${encodeURIComponent(conversationId)}/turns`,
      signalInit(signal),
    )
  },

  /** Cancel a queued/running turn durably. */
  cancelTurn(conversationId: string, itemId: string): Promise<TurnAccepted> {
    return request<TurnAccepted>(
      `/conversations/${encodeURIComponent(conversationId)}/turns/${encodeURIComponent(itemId)}/cancel`,
      { method: 'POST' },
    )
  },

  /** Current state of one run (owner-scoped). */
  getRun(runId: string, signal?: AbortSignal): Promise<AgentRun> {
    return request<AgentRun>(`/agent-runs/${encodeURIComponent(runId)}`, signalInit(signal))
  },

  /**
   * Cancel a running durable run (owner-scoped). When the run has a linked queue
   * item the server cancels it too, so this is the fallback for a restored run
   * whose `queue_item_id` is not known on the client.
   */
  cancelRun(runId: string, signal?: AbortSignal): Promise<AgentRunCancelResult> {
    return request<AgentRunCancelResult>(
      `/agent-runs/${encodeURIComponent(runId)}/cancel`,
      { method: 'POST', ...(signal ? { signal } : {}) },
    )
  },

  /**
   * The run this chat is waiting on, for a client with no local state (Stage 3).
   * Owner-scoped; returns all-null fields when the queue is disabled or the chat
   * is idle, so it is safe to call on every chat open.
   */
  activeRun(conversationId: string, signal?: AbortSignal): Promise<ActiveRunState> {
    return request<ActiveRunState>(
      `/conversations/${encodeURIComponent(conversationId)}/active-run`,
      signalInit(signal),
    )
  },

  /** Ordered events after `after` (for catch-up without a live connection). */
  events(runId: string, after = 0, signal?: AbortSignal): Promise<AgentRunEvent[]> {
    return request<AgentRunEvent[]>(
      `/agent-runs/${encodeURIComponent(runId)}/events?after=${after}`,
      signalInit(signal),
    )
  },
}

export interface AgentRunStreamHandlers {
  onEvent?: (event: AgentRunEvent) => void
}

/**
 * Consume `GET /agent-runs/{id}/stream` (SSE projection): the server first
 * replays durable events after `after`/`Last-Event-ID`, then follows live updates
 * and closes on a terminal status. Uses fetch + ReadableStream (not EventSource)
 * so the bearer token and the abort signal are handled by `authFetch`.
 */
export async function streamAgentRun(
  runId: string,
  after: number,
  handlers: AgentRunStreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  const query = after > 0 ? `?after=${after}` : ''
  const response = await authFetch(
    `/agent-runs/${encodeURIComponent(runId)}/stream${query}`,
    {
      headers: after > 0 ? { 'Last-Event-ID': String(after) } : {},
      signal,
    },
  )
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  if (!response.body) {
    return
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let eventName = ''
  let seq = 0
  let dataLines: string[] = []

  const dispatch = (): void => {
    const name = eventName || 'message'
    const rawData = dataLines.join('\n')
    eventName = ''
    dataLines = []
    if (!rawData.trim()) {
      return
    }
    let payload: unknown
    try {
      payload = JSON.parse(rawData)
    } catch {
      // A malformed frame is ignored; the DB stays the source of truth.
      return
    }
    handlers.onEvent?.({
      seq,
      type: name,
      payload: isRecord(payload) ? payload : {},
      created_at: new Date().toISOString(),
    })
  }

  const processLine = (rawLine: string): void => {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (!line) {
      dispatch()
      return
    }
    if (line.startsWith(':')) {
      // Keepalive comment.
      return
    }
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const rawValue = colon === -1 ? '' : line.slice(colon + 1)
    const value = rawValue.startsWith(' ') ? rawValue.slice(1) : rawValue
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      dataLines.push(value)
    } else if (field === 'id') {
      const parsed = Number(value)
      if (Number.isFinite(parsed)) {
        seq = parsed
      }
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        break
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
      let lineBreak = buffer.indexOf('\n')
      while (lineBreak !== -1) {
        processLine(buffer.slice(0, lineBreak))
        buffer = buffer.slice(lineBreak + 1)
        lineBreak = buffer.indexOf('\n')
      }
    }
    buffer += decoder.decode()
    if (buffer) {
      for (const line of buffer.split('\n')) {
        processLine(line)
      }
    }
    if (dataLines.length > 0) {
      dispatch()
    }
  } finally {
    reader.releaseLock()
  }
}

export const adminApi = {
  analytics(
    params: { days?: number; hours?: number } | number,
    signal?: AbortSignal,
  ): Promise<AnalyticsResponse> {
    const query = typeof params === 'number' ? { days: params } : params
    const qs = new URLSearchParams()
    if (query.hours != null) {
      qs.set('hours', String(query.hours))
    } else if (query.days != null) {
      qs.set('days', String(query.days))
    }
    return request<AnalyticsResponse>(`/admin/analytics?${qs.toString()}`, signalInit(signal))
  },

  diagnostics(signal?: AbortSignal): Promise<DiagnosticsSnapshot> {
    return request<DiagnosticsSnapshot>('/admin/diagnostics', signalInit(signal))
  },

  diagnosticsWorkers(signal?: AbortSignal): Promise<DiagnosticsWorkers> {
    return request<DiagnosticsWorkers>('/admin/diagnostics/workers', signalInit(signal))
  },

  diagnosticsHistory(
    hours: number,
    points: number,
    signal?: AbortSignal,
  ): Promise<DiagnosticsHistory> {
    const params = new URLSearchParams({
      hours: String(hours),
      points: String(points),
    })
    return request<DiagnosticsHistory>(
      `/admin/diagnostics/history?${params.toString()}`,
      signalInit(signal),
    )
  },

  diagnosticsLogs(
    service: DiagnosticsLogService,
    lines = 200,
    signal?: AbortSignal,
  ): Promise<DiagnosticsLog> {
    const params = new URLSearchParams({ lines: String(lines) })
    return request<DiagnosticsLog>(
      `/admin/diagnostics/logs/${encodeURIComponent(service)}?${params.toString()}`,
      signalInit(signal),
    )
  },

  async diagnosticsBundle(): Promise<Blob> {
    const response = await authFetch('/admin/diagnostics/bundle')
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  quotas(signal?: AbortSignal): Promise<QuotaList> {
    return request<QuotaList>('/admin/quotas', signalInit(signal))
  },

  updateQuota(userId: string, payload: QuotaUpdate): Promise<QuotaRead> {
    return request<QuotaRead>(
      `/admin/users/${encodeURIComponent(userId)}/quotas`,
      { method: 'PATCH', body: JSON.stringify(payload) },
    )
  },

  /** Reset a user's password (owner-only). Without `new_password` the server generates one. */
  resetPassword(
    userId: string,
    payload: AdminPasswordResetRequest = {},
  ): Promise<AdminPasswordResetResponse> {
    return request<AdminPasswordResetResponse>(
      `/admin/users/${encodeURIComponent(userId)}/password`,
      { method: 'POST', body: JSON.stringify(payload) },
    )
  },

  /** Users tab (Step 2.10.2, A2.3): list, change access, quotas, reset password. */
  users: {
    list(signal?: AbortSignal): Promise<AdminUserList> {
      return request<AdminUserList>('/admin/users', signalInit(signal))
    },

    updateAccess(id: string, payload: AdminUserAccessUpdate): Promise<AdminUser> {
      return request<AdminUser>(
        `/admin/users/${encodeURIComponent(id)}/access`,
        { method: 'PATCH', body: JSON.stringify(payload) },
      )
    },

    updateQuotas(userId: string, payload: QuotaUpdate): Promise<QuotaRead> {
      return request<QuotaRead>(
        `/admin/users/${encodeURIComponent(userId)}/quotas`,
        { method: 'PATCH', body: JSON.stringify(payload) },
      )
    },

    resetPassword(
      userId: string,
      payload: AdminPasswordResetRequest = {},
    ): Promise<AdminPasswordResetResponse> {
      return request<AdminPasswordResetResponse>(
        `/admin/users/${encodeURIComponent(userId)}/password`,
        { method: 'POST', body: JSON.stringify(payload) },
      )
    },

    /** Read a user's allowed presets; an empty `preset_keys` list means all presets (Step A4). */
    getPresetAccess(userId: string, signal?: AbortSignal): Promise<PresetAccess> {
      return request<PresetAccess>(
        `/admin/users/${encodeURIComponent(userId)}/preset-access`,
        signalInit(signal),
      )
    },

    /** Replace a user's allowed presets; an empty list restores access to all presets (Step A4). */
    setPresetAccess(userId: string, presetKeys: string[]): Promise<PresetAccess> {
      return request<PresetAccess>(
        `/admin/users/${encodeURIComponent(userId)}/preset-access`,
        { method: 'PUT', body: JSON.stringify({ preset_keys: presetKeys }) },
      )
    },
  },

  invites: {
    list(signal?: AbortSignal): Promise<InviteList> {
      return request<InviteList>('/admin/invites', signalInit(signal))
    },
    create(payload: InviteCreate): Promise<InviteCreated> {
      return request<InviteCreated>('/admin/invites', jsonBody(payload))
    },
    /** Edit an invite's label/expiry/cap. Omitted fields stay unchanged. */
    update(id: string, payload: InviteUpdate): Promise<InviteRead> {
      return request<InviteRead>(
        `/admin/invites/${encodeURIComponent(id)}`,
        jsonBodyWith(payload, { method: 'PATCH' }),
      )
    },

    revoke(id: string): Promise<InviteRead> {
      return request<InviteRead>(
        `/admin/invites/${encodeURIComponent(id)}/revoke`,
        { method: 'POST' },
      )
    },

    /** Permanently delete an invite (distinct from revoke). Returns 204. */
    remove(id: string): Promise<void> {
      return request<void>(
        `/admin/invites/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      )
    },
  },

  /** Server settings tab (Step A5.3): editable defaults + read-only env values. */
  settings: {
    get(signal?: AbortSignal): Promise<AdminSettings> {
      return request<AdminSettings>('/admin/settings', signalInit(signal))
    },

    /** Patch a subset of editable settings; returns the full settings object. */
    update(patch: AdminSettingsPatch): Promise<AdminSettings> {
      return request<AdminSettings>('/admin/settings', {
        method: 'PATCH',
        body: JSON.stringify(patch),
      })
    },
  },

  /** Admin action log (Step A5.3): who did what and when (read-only). */
  audit: {
    list(params: AdminAuditQuery = {}, signal?: AbortSignal): Promise<AdminAuditList> {
      const qs = new URLSearchParams()
      if (params.action) {
        qs.set('action', params.action)
      }
      if (params.actor_id) {
        qs.set('actor_id', params.actor_id)
      }
      if (params.from) {
        qs.set('from', params.from)
      }
      if (params.to) {
        qs.set('to', params.to)
      }
      if (typeof params.limit === 'number') {
        qs.set('limit', String(params.limit))
      }
      if (typeof params.offset === 'number') {
        qs.set('offset', String(params.offset))
      }
      const suffix = qs.toString()
      return request<AdminAuditList>(
        `/admin/audit${suffix ? `?${suffix}` : ''}`,
        signalInit(signal),
      )
    },
  },

  /** Owner's AITunnel provider-billing snapshots: actual provider spend (facts). */
  providerBilling: {
    list(signal?: AbortSignal): Promise<ProviderBillingList> {
      return request<ProviderBillingList>('/admin/provider-billing', signalInit(signal))
    },

    refresh(payload: ProviderBillingRefreshRequest): Promise<ProviderBillingSnapshot> {
      return request<ProviderBillingSnapshot>(
        '/admin/provider-billing/refresh',
        jsonBody(payload),
      )
    },
  },

  /** Platform (owner-scoped) API keys for managed/trial users (Step 2.10.2, A2.1). */
  platformProviders: {
    list(signal?: AbortSignal): Promise<PlatformProviderList> {
      return request<PlatformProviderList>('/admin/platform-providers', signalInit(signal))
    },

    create(payload: PlatformProviderCreate): Promise<PlatformProvider> {
      return request<PlatformProvider>('/admin/platform-providers', jsonBody(payload))
    },

    update(id: string, payload: PlatformProviderUpdate): Promise<PlatformProvider> {
      return request<PlatformProvider>(
        `/admin/platform-providers/${encodeURIComponent(id)}`,
        { method: 'PATCH', body: JSON.stringify(payload) },
      )
    },

    remove(id: string): Promise<void> {
      return request<void>(
        `/admin/platform-providers/${encodeURIComponent(id)}`,
        { method: 'DELETE' },
      )
    },

    /**
     * Discover the platform provider's models using its server-side stored key
     * (owner-only). Returns the same shape as `providerProfilesApi.discoverModels`.
     */
    discoverModels(id: string, signal?: AbortSignal): Promise<ModelDiscoveryResult> {
      return request<ModelDiscoveryResult>(
        `/admin/platform-providers/${encodeURIComponent(id)}/discover-models`,
        { method: 'POST', ...signalInit(signal) },
      )
    },
  },
}

export const exportApi = {
  /** Download the user's full data archive (.synchro ZIP) as a Blob. */
  async download(signal?: AbortSignal): Promise<Blob> {
    const response = await authFetch('/export', signal ? { signal } : {})
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return await response.blob()
  },

  // `import` is a valid identifier here (ES5+ allows reserved words as property names).
  async import(file: File): Promise<ImportReport> {
    // multipart/form-data: the browser sets the boundary, so we must not set Content-Type.
    const form = new FormData()
    form.append('file', file)
    const response = await authFetch('/import', { method: 'POST', body: form })
    if (!response.ok) {
      throw await errorFromResponse(response)
    }
    return (await response.json()) as ImportReport
  },
}

/** Programmatically trigger a browser download of a Blob (files panel, project manager). */
export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
