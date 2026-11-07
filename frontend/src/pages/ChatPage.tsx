import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { ChatActionError } from '../components/chat/ChatActionError'
import { ChatDialogs } from '../components/chat/ChatDialogs'
import { ChatHeader } from '../components/chat/ChatHeader'
import { ChatErrorState, ChatSkeleton } from '../components/chat/ChatStates'
import { ChatSettingsModal } from '../components/chat/ChatSettingsModal'
import { ChatTabs } from '../components/chat/ChatTabs'
import { Composer } from '../components/chat/Composer'
import { MessageList } from '../components/chat/MessageList'
import { ProjectPickerDialog } from '../components/chat/ProjectPickerDialog'
import { FlowHeader } from '../components/flow/FlowHeader'
import { useShell } from '../components/layout/ShellContext'
import { ArrowDownIcon } from '../components/ui/Icons'
import { useAutoScroll } from '../hooks/useAutoScroll'
import { useChatStream } from '../hooks/useChatStream'
import { useChatTabs } from '../hooks/useChatTabs'
import { useConversation } from '../hooks/useConversation'
import { useConversationActions } from '../hooks/useConversationActions'
import { useConversationCache } from '../hooks/useConversationCache'
import { useConversationUsage } from '../hooks/useConversationUsage'
import { useFlowActions } from '../hooks/useFlowActions'
import { useFlowVoice } from '../hooks/useFlowVoice'
import { useMessages } from '../hooks/useMessages'
import { useProject } from '../hooks/useProject'
import { useLanguage } from '../i18n/LanguageProvider'
import { findPreset } from '../lib/conversations'
import { nextTabAfterClose } from '../lib/chatTabs'
import { persistAutoScroll, readAutoScroll } from '../lib/chatPrefs'
import { effectiveChatProvider } from '../lib/providers'
import { useAuth } from '../auth/AuthContext'
import { useWorkspace } from '../workspace/WorkspaceContext'

export function ChatPage(): JSX.Element {
  const { t } = useTranslation()
  const { conversationId } = useParams<{ conversationId: string }>()
  const navigate = useNavigate()
  const { openSidebar } = useShell()
  const { user } = useAuth()
  const {
    models,
    modelsLoading,
    agents: catalogAgents,
    presets,
    providerProfiles,
    projects,
    refreshConversations,
    replaceConversation,
    rememberFlow,
  } = useWorkspace()
  const { language } = useLanguage()
  const conversationCache = useConversationCache(user?.id ?? null)
  const { conversation, loading, error, reload, apply } = useConversation(
    conversationId,
    conversationCache,
  )
  const chatTabs = useChatTabs(user?.id ?? null)
  const usage = useConversationUsage(conversationId, conversation?.message_count)
  const projectState = useProject(conversation?.project_id ?? undefined)
  const messages = useMessages(conversationId, conversationCache)
  const stream = useChatStream()
  const actions = useConversationActions({
    conversation,
    apply,
    resetStream: stream.reset,
  })
  const scrollRef = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [tagsOpen, setTagsOpen] = useState(false)
  const [projectOpen, setProjectOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const autoScrollUserId = user?.id ?? null
  const [autoScroll, setAutoScroll] = useState<boolean>(() => readAutoScroll(autoScrollUserId))
  const isFlow = conversation?.mode === 'flow'
  const lastAssistant = useMemo(() => {
    for (let index = messages.items.length - 1; index >= 0; index -= 1) {
      const message = messages.items[index]
      if (message?.role === 'assistant') {
        return message
      }
    }
    return null
  }, [messages.items])
  const voice = useFlowVoice({
    language,
    conversationId,
    draft,
    setDraft,
    lastAssistant,
  })
  const flow = useFlowActions({
    conversation,
    apply,
    resetStream: stream.reset,
    reloadConversation: reload,
    reloadMessages: messages.reload,
    onReset: () => {
      voice.stopRecognition()
      voice.stopSpeaking()
      setDraft('')
    },
  })
  const projectProvider = projectState.project?.provider ?? null
  const chatProvider = effectiveChatProvider(
    providerProfiles,
    conversation?.provider_profile_id,
    projectProvider,
  )
  const chatModels = useMemo(() => {
    const base = chatProvider
      ? chatProvider.models.map((model) => {
          const prices = chatProvider.prices?.[model]
          return {
            id: model,
            name: model,
            provider: chatProvider.model_providers?.[model] ?? '',
            input_price: prices?.[0] ?? null,
            output_price: prices?.[1] ?? null,
          }
        })
      : models
    const current = conversation?.model
    if (!current || base.some((model) => model.id === current)) {
      return base
    }
    // Keep a legacy model selectable even if the chat's API no longer lists it.
    return [
      {
        id: current,
        name: current,
        provider: chatProvider?.kind ?? 'mock',
        input_price: null,
        output_price: null,
      },
      ...base,
    ]
  }, [chatProvider, conversation?.model, models])
  const chatPreset = useMemo(
    () => findPreset(presets, conversation?.preset_key),
    [conversation?.preset_key, presets],
  )

  const scrollKey = [
    messages.items.length,
    messages.hasMore ? 1 : 0,
    stream.optimisticUser ? 1 : 0,
    stream.text.length,
    stream.streaming ? 1 : 0,
  ].join(':')
  const { atBottom, scrollToBottom, scrollOnce } = useAutoScroll(scrollRef, scrollKey, autoScroll)

  // Re-read the preference when the active user changes, then keep it persisted.
  useEffect(() => {
    setAutoScroll(readAutoScroll(autoScrollUserId))
  }, [autoScrollUserId])

  const handleSetAutoScroll = useCallback(
    (value: boolean): void => {
      setAutoScroll(value)
      persistAutoScroll(autoScrollUserId, value)
    },
    [autoScrollUserId],
  )

  useEffect(() => {
    stream.reset()
    actions.clearActionError()
    setDraft('')
    setTagsOpen(false)
    setProjectOpen(false)
    setSettingsOpen(false)
    scrollToBottom('auto')
    // Reset local state only when the chat changes; helpers are stable enough here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId])

  useEffect(() => {
    if (conversation?.mode === 'flow') {
      rememberFlow(conversation.id)
    }
  }, [conversation?.id, conversation?.mode, rememberFlow])

  // Keep an open tab entry for the loaded chat and refresh its title/mode on rename.
  // Deps are scalar ids plus the stable upsert callback: when the active tab is
  // closed the whole `chatTabs` object changes identity, so depending on it would
  // re-upsert the still-mounted conversation and resurrect the just-closed tab.
  useEffect(() => {
    if (!conversation) {
      return
    }
    chatTabs.upsert({
      id: conversation.id,
      title: conversation.title,
      mode: conversation.mode,
    })
  }, [conversation?.id, conversation?.title, conversation?.mode, chatTabs.upsert])

  const handleSelectTab = useCallback(
    (id: string) => {
      if (id !== conversationId) {
        navigate(`/c/${id}`)
      }
    },
    [conversationId, navigate],
  )

  const handleCloseTab = useCallback(
    (id: string) => {
      // Pick the destination from the current list before closing so navigation
      // targets the adjacent tab; closing an inactive tab never navigates.
      const nextTab = nextTabAfterClose(chatTabs.tabs, id)
      chatTabs.close(id)
      if (id !== conversationId) {
        return
      }
      if (nextTab) {
        navigate(`/c/${nextTab.id}`)
      } else {
        navigate('/')
      }
    },
    [chatTabs.tabs, conversationId, navigate],
  )

  useEffect(() => {
    if (conversation?.mode === 'flow') {
      rememberFlow(conversation.id)
    }
  }, [conversation?.id, conversation?.mode, rememberFlow])

  const refreshAfterStream = useCallback(async (): Promise<void> => {
    await Promise.allSettled([reload(), messages.reload(), refreshConversations()])
  }, [messages.reload, refreshConversations, reload])

  const handleSend = useCallback((): void => {
    if (!conversation) {
      return
    }
    const content = draft.trim()
    if (!content) {
      return
    }
    const lastSequence = messages.items[messages.items.length - 1]?.sequence ?? 0
    voice.stopRecognition()
    setDraft('')
    actions.clearActionError()
    if (autoScroll) {
      scrollToBottom()
    } else {
      scrollOnce()
    }
    void stream.send({
      conversationId: conversation.id,
      content,
      // Let the server keep the chat's model and fall back when its provider
      // profile was disabled or deleted. An explicit choice is already PATCHed
      // into the conversation by the header.
      model: '',
      sequence: lastSequence + 1,
      onSettled: refreshAfterStream,
    })
  }, [
    actions,
    autoScroll,
    conversation,
    draft,
    messages.items,
    refreshAfterStream,
    scrollOnce,
    scrollToBottom,
    stream,
    voice.stopRecognition,
  ])

  if (!conversationId) {
    return <Navigate to="/" replace />
  }

  if (!conversation) {
    // Keep the tab bar mounted while a not-yet-cached chat loads or fails so
    // switching tabs never blanks the layout with a full-screen spinner.
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <ChatTabs
          tabs={chatTabs.tabs}
          activeId={conversationId}
          onSelect={handleSelectTab}
          onClose={handleCloseTab}
        />
        {loading ? (
          <ChatSkeleton onOpenSidebar={openSidebar} />
        ) : (
          <ChatErrorState
            message={error ?? t('chat.notFound')}
            onRetry={() => void reload()}
            onBack={() => navigate('/')}
            onOpenSidebar={openSidebar}
          />
        )}
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ChatTabs
        tabs={chatTabs.tabs}
        activeId={conversationId}
        onSelect={handleSelectTab}
        onClose={handleCloseTab}
      />
      <div
        id="chat-panel"
        role="tabpanel"
        aria-label={conversation.title || t('common.untitled')}
        tabIndex={-1}
        className="flex min-h-0 flex-1 flex-col"
      >
        {isFlow ? (
          <FlowHeader
          conversation={conversation}
          streaming={stream.streaming}
          notesOpen={flow.notesOpen}
          onOpenNotes={flow.openNotes}
          onRequestReset={flow.requestReset}
          onOpenPromote={flow.openPromote}
          onOpenSidebar={openSidebar}
          voiceSupported={voice.synthesisSupported}
          speechEnabled={voice.speechEnabled}
          speaking={voice.speaking}
          onToggleSpeech={voice.toggleSpeech}
          onStopSpeaking={voice.stopSpeaking}
        />
      ) : (
        <ChatHeader
          conversation={conversation}
          onOpenProject={() => setProjectOpen(true)}
          onOpenSettings={() => setSettingsOpen(true)}
          onOpenSidebar={openSidebar}
          onPatch={actions.patchConversation}
          onRequestDelete={actions.requestDelete}
        />
      )}

      {actions.actionError || flow.error ? (
        <ChatActionError
          message={actions.actionError ?? flow.error ?? ''}
          onDismiss={() => {
            actions.clearActionError()
            flow.clearError()
          }}
        />
      ) : null}

      <div className="relative min-h-0 flex-1">
        <div ref={scrollRef} className="h-full overflow-y-auto overscroll-contain">
          <MessageList
            messages={messages.items}
            loading={messages.loading}
            hasMore={messages.hasMore}
            loadingOlder={messages.loadingOlder}
            loadError={messages.error}
            onRetry={() => void messages.reload()}
            onLoadOlder={() => void messages.loadOlder()}
            optimisticUser={stream.optimisticUser}
            streaming={stream.streaming}
            streamText={stream.text}
            tool={stream.tool}
            streamError={stream.error}
            stopped={stream.stopped}
            onSuggestion={(suggestion) => {
              setDraft(suggestion)
              window.setTimeout(() => document.getElementById('composer')?.focus(), 0)
            }}
            emptyTitle={isFlow ? t('flow.emptyTitle') : undefined}
            emptyDescription={isFlow ? t('flow.emptyDescription') : undefined}
          />
        </div>

        {!atBottom ? (
          <button
            type="button"
            onClick={() => scrollToBottom()}
            aria-label={t('chat.scrollToLatest')}
            className="absolute bottom-4 right-4 z-10 flex h-10 w-10 items-center justify-center rounded-full border border-white/10 bg-ink-800/95 text-slate-300 shadow-panel backdrop-blur transition-colors hover:bg-ink-700 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <ArrowDownIcon className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      <Composer
        value={draft}
        onChange={setDraft}
        onSend={handleSend}
        onStop={stream.stop}
        streaming={stream.streaming}
        queue={stream.queue}
        onCancelQueueItem={stream.cancelQueueItem}
        micVisible={isFlow}
        micSupported={voice.recognitionSupported}
        listening={voice.listening}
        micError={voice.recognitionErrorKey ? t(voice.recognitionErrorKey) : null}
        onToggleMic={voice.toggleRecognition}
      />

      <ChatDialogs
        conversation={conversation}
        isFlow={isFlow}
        actions={actions}
        flow={flow}
        tagsOpen={tagsOpen}
        onCloseTags={() => setTagsOpen(false)}
      />

      {!isFlow ? (
        <ProjectPickerDialog
          open={projectOpen}
          conversation={conversation}
          projects={projects}
          agents={catalogAgents}
          onClose={() => setProjectOpen(false)}
          onSaved={(updated) => {
            apply(updated)
            replaceConversation(updated)
            void refreshConversations()
          }}
        />
      ) : null}

      {!isFlow ? (
        <ChatSettingsModal
          open={settingsOpen}
          onClose={() => setSettingsOpen(false)}
          conversation={conversation}
          models={chatModels}
          modelsLoading={chatProvider ? false : modelsLoading}
          provider={chatProvider}
          providerProfiles={providerProfiles}
          preset={chatPreset ?? null}
          projectAgents={projectState.project?.agents ?? []}
          catalogAgents={catalogAgents}
          streaming={stream.streaming}
          usage={usage.usage}
          autoScroll={autoScroll}
          onAutoScroll={handleSetAutoScroll}
          onPatch={actions.patchConversation}
          onSaveSummary={actions.saveSummary}
          onEditTags={() => {
            setSettingsOpen(false)
            setTagsOpen(true)
          }}
        />
      ) : null}
      </div>
    </div>
  )
}
