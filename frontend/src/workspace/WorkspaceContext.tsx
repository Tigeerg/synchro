import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { useNavigate } from 'react-router-dom'
import { conversationsApi, flowApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type {
  Agent,
  Conversation,
  CreateConversationRequest,
  Model,
  Preset,
  Project,
  ProviderProfile,
  Skill,
  Tag,
  UserPreset,
  UserRole,
} from '../api/types'
import { useCatalog } from '../hooks/useCatalog'
import { useUserPresets } from '../hooks/useUserPresets'
import { FLOW_CONVERSATION_STORAGE_KEY } from '../lib/constants'
import { findPreset } from '../lib/conversations'
import { userPresetKey } from '../lib/userPresets'
import {
  EMPTY_FILTERS,
  useConversations,
  type ConversationFilters,
} from '../hooks/useConversations'
import { useModels } from '../hooks/useModels'
import { useProjects } from '../hooks/useProjects'
import { useProviderProfiles } from '../hooks/useProviderProfiles'
import { useSkills } from '../hooks/useSkills'
import { useTags } from '../hooks/useTags'

interface WorkspaceContextValue {
  conversations: Conversation[]
  total: number
  conversationsLoading: boolean
  conversationsError: string | null
  filters: ConversationFilters
  setFilters: (patch: Partial<ConversationFilters>) => void
  refreshConversations: () => Promise<void>
  replaceConversation: (conversation: Conversation) => void
  removeConversation: (id: string) => void
  tags: Tag[]
  tagsLoading: boolean
  tagsError: string | null
  refreshTags: () => Promise<void>
  createTag: (name: string, color: string) => Promise<Tag>
  models: Model[]
  defaultModel: string
  provider: string
  modelsLoading: boolean
  modelsError: string | null
  refreshModels: () => Promise<void>
  presets: Preset[]
  agents: Agent[]
  catalogLoading: boolean
  catalogError: string | null
  refreshCatalog: () => Promise<void>
  providerProfiles: ProviderProfile[]
  providerProfilesLoading: boolean
  providerProfilesError: string | null
  refreshProviderProfiles: () => Promise<void>
  skills: Skill[]
  skillsLoading: boolean
  skillsError: string | null
  refreshSkills: () => Promise<void>
  projects: Project[]
  projectsLoading: boolean
  projectsError: string | null
  refreshProjects: () => Promise<void>
  startNewChat: () => Promise<void>
  creatingChat: boolean
  createError: string | null
  clearCreateError: () => void
  startPresetChat: (presetKey: string) => Promise<void>
  creatingPresetKey: string | null
  presetChatError: string | null
  clearPresetChatError: () => void
  /** The user's own presets/roles (stage 2.3); only their own texts, never base prompts. */
  userPresets: UserPreset[]
  userRoles: UserRole[]
  userPresetsLoading: boolean
  userPresetsError: string | null
  refreshUserPresets: () => Promise<void>
  startUserPresetChat: (presetId: string) => Promise<void>
  creatingUserPresetKey: string | null
  userPresetChatError: string | null
  clearUserPresetChatError: () => void
  startFlow: () => Promise<void>
  startingFlow: boolean
  flowError: string | null
  clearFlowError: () => void
  flowConversationId: string | null
  rememberFlow: (id: string) => void
}

function readStoredFlowId(): string | null {
  if (typeof window === 'undefined') {
    return null
  }
  try {
    const value = window.localStorage.getItem(FLOW_CONVERSATION_STORAGE_KEY)
    return value && value.trim() ? value : null
  } catch {
    return null
  }
}

function persistFlowId(id: string | null): void {
  if (typeof window === 'undefined') {
    return
  }
  try {
    if (id) {
      window.localStorage.setItem(FLOW_CONVERSATION_STORAGE_KEY, id)
    } else {
      window.localStorage.removeItem(FLOW_CONVERSATION_STORAGE_KEY)
    }
  } catch {
    // Private mode or a disabled storage must not break Flow navigation.
  }
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)

export function WorkspaceProvider({ children }: { children: ReactNode }): JSX.Element {
  const [filters, setFiltersState] = useState<ConversationFilters>(EMPTY_FILTERS)
  const [creatingChat, setCreatingChat] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [creatingPresetKey, setCreatingPresetKey] = useState<string | null>(null)
  const [presetChatError, setPresetChatError] = useState<string | null>(null)
  const [startingFlow, setStartingFlow] = useState(false)
  const [flowError, setFlowError] = useState<string | null>(null)
  const [creatingUserPresetKey, setCreatingUserPresetKey] = useState<string | null>(null)
  const [userPresetChatError, setUserPresetChatError] = useState<string | null>(null)
  const [flowConversationId, setFlowConversationId] = useState<string | null>(() =>
    readStoredFlowId(),
  )
  const creatingRef = useRef(false)
  const creatingPresetRef = useRef(false)
  const creatingUserPresetRef = useRef(false)
  const startingFlowRef = useRef(false)
  const conversationsState = useConversations(filters)
  const tagsState = useTags()
  const modelsState = useModels()
  const catalogState = useCatalog()
  const projectsState = useProjects()
  const providerProfilesState = useProviderProfiles()
  const skillsState = useSkills()
  const userPresetsState = useUserPresets()
  const navigate = useNavigate()

  const setFilters = useCallback((patch: Partial<ConversationFilters>): void => {
    setFiltersState((current) => ({ ...current, ...patch }))
  }, [])

  const startNewChat = useCallback(async (): Promise<void> => {
    if (creatingRef.current) {
      return
    }
    creatingRef.current = true
    setCreatingChat(true)
    setCreateError(null)
    try {
      const created = await conversationsApi.create(
        modelsState.defaultModel ? { model: modelsState.defaultModel } : {},
      )
      await conversationsState.refresh()
      navigate(`/c/${created.id}`)
    } catch (caught) {
      setCreateError(toUserMessage(caught))
    } finally {
      creatingRef.current = false
      setCreatingChat(false)
    }
  }, [conversationsState, modelsState.defaultModel, navigate])

  const startPresetChat = useCallback(
    async (presetKey: string): Promise<void> => {
      if (creatingPresetRef.current) {
        return
      }
      const preset = findPreset(catalogState.presets, presetKey)
      if (!preset) {
        return
      }
      creatingPresetRef.current = true
      setCreatingPresetKey(presetKey)
      setPresetChatError(null)
      try {
        const payload: CreateConversationRequest = { preset_key: presetKey }
        const agentKey = preset.default_agent_keys[0]
        if (agentKey) {
          payload.agent_key = agentKey
        }
        if (modelsState.defaultModel) {
          payload.model = modelsState.defaultModel
        }
        const created = await conversationsApi.create(payload)
        await conversationsState.refresh()
        navigate(`/c/${created.id}`)
      } catch (caught) {
        setPresetChatError(toUserMessage(caught))
      } finally {
        creatingPresetRef.current = false
        setCreatingPresetKey(null)
      }
    },
    [catalogState.presets, conversationsState, modelsState.defaultModel, navigate],
  )

  const startUserPresetChat = useCallback(
    async (presetId: string): Promise<void> => {
      if (creatingUserPresetRef.current) {
        return
      }
      const userPreset = userPresetsState.userPresets.find((item) => item.id === presetId)
      if (!userPreset) {
        return
      }
      creatingUserPresetRef.current = true
      setCreatingUserPresetKey(userPresetKey(presetId))
      setUserPresetChatError(null)
      try {
        const payload: CreateConversationRequest = { preset_key: userPresetKey(presetId) }
        const firstRole = [...userPreset.roles]
          .sort((a, b) => a.position - b.position)
          .find((role) => role && role.enabled !== false)
        if (firstRole?.role_key) {
          payload.agent_key = firstRole.role_key
        }
        if (modelsState.defaultModel) {
          payload.model = modelsState.defaultModel
        }
        const created = await conversationsApi.create(payload)
        await conversationsState.refresh()
        navigate(`/c/${created.id}`)
      } catch (caught) {
        setUserPresetChatError(toUserMessage(caught))
      } finally {
        creatingUserPresetRef.current = false
        setCreatingUserPresetKey(null)
      }
    },
    [conversationsState, modelsState.defaultModel, navigate, userPresetsState.userPresets],
  )

  const rememberFlow = useCallback((id: string): void => {
    if (!id) {
      return
    }
    setFlowConversationId(id)
    persistFlowId(id)
  }, [])

  const startFlow = useCallback(async (): Promise<void> => {
    if (startingFlowRef.current) {
      return
    }
    startingFlowRef.current = true
    setStartingFlow(true)
    setFlowError(null)
    try {
      const flow = await flowApi.get()
      rememberFlow(flow.id)
      navigate(`/c/${flow.id}`)
    } catch (caught) {
      setFlowError(toUserMessage(caught))
    } finally {
      startingFlowRef.current = false
      setStartingFlow(false)
    }
  }, [navigate, rememberFlow])

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      conversations: conversationsState.items,
      total: conversationsState.total,
      conversationsLoading: conversationsState.loading,
      conversationsError: conversationsState.error,
      filters,
      setFilters,
      refreshConversations: conversationsState.refresh,
      replaceConversation: conversationsState.replaceConversation,
      removeConversation: conversationsState.removeConversation,
      tags: tagsState.tags,
      tagsLoading: tagsState.loading,
      tagsError: tagsState.error,
      refreshTags: tagsState.refresh,
      createTag: tagsState.createTag,
      models: modelsState.models,
      defaultModel: modelsState.defaultModel,
      provider: modelsState.provider,
      modelsLoading: modelsState.loading,
      modelsError: modelsState.error,
      refreshModels: modelsState.refresh,
      presets: catalogState.presets,
      agents: catalogState.agents,
      catalogLoading: catalogState.loading,
      catalogError: catalogState.error,
      refreshCatalog: catalogState.refresh,
      providerProfiles: providerProfilesState.items,
      providerProfilesLoading: providerProfilesState.loading,
      providerProfilesError: providerProfilesState.error,
      refreshProviderProfiles: providerProfilesState.refresh,
      skills: skillsState.skills,
      skillsLoading: skillsState.loading,
      skillsError: skillsState.error,
      refreshSkills: skillsState.refresh,
      projects: projectsState.items,
      projectsLoading: projectsState.loading,
      projectsError: projectsState.error,
      refreshProjects: projectsState.refresh,
      startNewChat,
      creatingChat,
      createError,
      clearCreateError: () => setCreateError(null),
      startPresetChat,
      creatingPresetKey,
      presetChatError,
      clearPresetChatError: () => setPresetChatError(null),
      userPresets: userPresetsState.userPresets,
      userRoles: userPresetsState.userRoles,
      userPresetsLoading: userPresetsState.loading,
      userPresetsError: userPresetsState.error,
      refreshUserPresets: userPresetsState.refresh,
      startUserPresetChat,
      creatingUserPresetKey,
      userPresetChatError,
      clearUserPresetChatError: () => setUserPresetChatError(null),
      startFlow,
      startingFlow,
      flowError,
      clearFlowError: () => setFlowError(null),
      flowConversationId,
      rememberFlow,
    }),
    [
      catalogState,
      conversationsState,
      createError,
      creatingChat,
      creatingPresetKey,
      creatingUserPresetKey,
      filters,
      flowConversationId,
      flowError,
      modelsState,
      presetChatError,
      projectsState,
      providerProfilesState,
      rememberFlow,
      setFilters,
      skillsState,
      startFlow,
      startPresetChat,
      startingFlow,
      startNewChat,
      startUserPresetChat,
      tagsState,
      userPresetChatError,
      userPresetsState,
    ],
  )

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>
}

export function useWorkspace(): WorkspaceContextValue {
  const context = useContext(WorkspaceContext)
  if (!context) {
    throw new Error('useWorkspace must be used inside WorkspaceProvider')
  }
  return context
}
