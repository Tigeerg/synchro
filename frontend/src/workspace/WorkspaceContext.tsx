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
import type { Agent, Conversation, Model, Preset, ProviderProfile, Skill, Tag } from '../api/types'
import { useCatalog } from '../hooks/useCatalog'
import { FLOW_CONVERSATION_STORAGE_KEY } from '../lib/constants'
import {
  EMPTY_FILTERS,
  useConversations,
  type ConversationFilters,
} from '../hooks/useConversations'
import { useModels } from '../hooks/useModels'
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
  startNewChat: () => Promise<void>
  creatingChat: boolean
  createError: string | null
  clearCreateError: () => void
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
  const [startingFlow, setStartingFlow] = useState(false)
  const [flowError, setFlowError] = useState<string | null>(null)
  const [flowConversationId, setFlowConversationId] = useState<string | null>(() =>
    readStoredFlowId(),
  )
  const creatingRef = useRef(false)
  const startingFlowRef = useRef(false)
  const conversationsState = useConversations(filters)
  const tagsState = useTags()
  const modelsState = useModels()
  const catalogState = useCatalog()
  const providerProfilesState = useProviderProfiles()
  const skillsState = useSkills()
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
      startNewChat,
      creatingChat,
      createError,
      clearCreateError: () => setCreateError(null),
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
      filters,
      flowConversationId,
      flowError,
      modelsState,
      providerProfilesState,
      rememberFlow,
      setFilters,
      skillsState,
      startFlow,
      startingFlow,
      startNewChat,
      tagsState,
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
