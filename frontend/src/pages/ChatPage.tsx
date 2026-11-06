import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { ChatActionError } from '../components/chat/ChatActionError'
import { ChatHeader } from '../components/chat/ChatHeader'
import { ChatErrorState, ChatLoading } from '../components/chat/ChatStates'
import { Composer } from '../components/chat/Composer'
import { MessageList } from '../components/chat/MessageList'
import { SummaryPanel } from '../components/chat/SummaryPanel'
import { TagPicker } from '../components/chat/TagPicker'
import { useShell } from '../components/layout/ShellContext'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { ArrowDownIcon } from '../components/ui/Icons'
import { useAutoScroll } from '../hooks/useAutoScroll'
import { useChatStream } from '../hooks/useChatStream'
import { useConversation } from '../hooks/useConversation'
import { useConversationActions } from '../hooks/useConversationActions'
import { useMessages } from '../hooks/useMessages'
import { useProject } from '../hooks/useProject'
import { effectiveChatProvider } from '../lib/providers'
import { useWorkspace } from '../workspace/WorkspaceContext'

export function ChatPage(): JSX.Element {
  const { t } = useTranslation()
  const { conversationId } = useParams<{ conversationId: string }>()
  const navigate = useNavigate()
  const { openSidebar } = useShell()
  const { models, modelsLoading, agents: catalogAgents, providerProfiles, refreshConversations } =
    useWorkspace()
  const { conversation, loading, error, reload, apply } = useConversation(conversationId)
  const projectState = useProject(conversation?.project_id ?? undefined)
  const messages = useMessages(conversationId)
  const stream = useChatStream()
  const actions = useConversationActions({
    conversation,
    apply,
    resetStream: stream.reset,
  })
  const scrollRef = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [tagsOpen, setTagsOpen] = useState(false)
  const projectProvider = projectState.project?.provider ?? null
  const chatProvider = effectiveChatProvider(
    providerProfiles,
    conversation?.provider_profile_id,
    projectProvider,
  )
  const chatModels = useMemo(() => {
    const base = chatProvider
      ? chatProvider.models.map((model) => ({
          id: model,
          name: model,
          provider: chatProvider.kind,
        }))
      : models
    const current = conversation?.model
    if (!current || base.some((model) => model.id === current)) {
      return base
    }
    // Keep a legacy model selectable even if the chat's API no longer lists it.
    return [{ id: current, name: current, provider: chatProvider?.kind ?? 'mock' }, ...base]
  }, [chatProvider, conversation?.model, models])

  const scrollKey = [
    messages.items.length,
    messages.hasMore ? 1 : 0,
    stream.optimisticUser ? 1 : 0,
    stream.text.length,
    stream.streaming ? 1 : 0,
  ].join(':')
  const { atBottom, scrollToBottom } = useAutoScroll(scrollRef, scrollKey)

  useEffect(() => {
    stream.reset()
    actions.clearActionError()
    setDraft('')
    setSummaryOpen(false)
    setTagsOpen(false)
    scrollToBottom('auto')
    // Reset local state only when the chat changes; helpers are stable enough here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId])

  useEffect(() => {
    if (summaryOpen) {
      scrollToBottom('auto')
    }
  }, [summaryOpen, scrollToBottom])

  const refreshAfterStream = useCallback(async (): Promise<void> => {
    await Promise.allSettled([reload(), messages.reload(), refreshConversations()])
  }, [messages.reload, refreshConversations, reload])

  const handleSend = useCallback((): void => {
    if (!conversation || stream.streaming) {
      return
    }
    const content = draft.trim()
    if (!content) {
      return
    }
    const lastSequence = messages.items[messages.items.length - 1]?.sequence ?? 0
    setDraft('')
    actions.clearActionError()
    scrollToBottom()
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
    conversation,
    draft,
    messages.items,
    refreshAfterStream,
    scrollToBottom,
    stream,
  ])

  if (!conversationId) {
    return <Navigate to="/" replace />
  }

  if (loading && !conversation) {
    return <ChatLoading onOpenSidebar={openSidebar} />
  }

  if (!conversation) {
    return (
      <ChatErrorState
        message={error ?? t('chat.notFound')}
        onRetry={() => void reload()}
        onBack={() => navigate('/')}
        onOpenSidebar={openSidebar}
      />
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ChatHeader
        conversation={conversation}
        models={chatModels}
        modelsLoading={chatProvider ? false : modelsLoading}
        provider={chatProvider}
        projectAgents={projectState.project?.agents ?? []}
        catalogAgents={catalogAgents}
        streaming={stream.streaming}
        summaryOpen={summaryOpen}
        onToggleSummary={() => setSummaryOpen((value) => !value)}
        onOpenTags={() => setTagsOpen(true)}
        onOpenSidebar={openSidebar}
        onPatch={actions.patchConversation}
        onRequestDelete={actions.requestDelete}
      />

      {actions.actionError ? (
        <ChatActionError message={actions.actionError} onDismiss={actions.clearActionError} />
      ) : null}

      <SummaryPanel summary={conversation.summary} open={summaryOpen} onSave={actions.saveSummary} />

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
      />

      <TagPicker
        open={tagsOpen}
        conversation={conversation}
        onClose={() => setTagsOpen(false)}
        onUpdated={actions.handleTagUpdated}
      />

      <ConfirmDialog
        open={actions.deleteOpen}
        title={t('chat.deleteTitle')}
        description={t('chat.deleteDescription', {
          title: conversation.title || t('common.untitled'),
        })}
        confirmLabel={t('chat.deleteConfirm')}
        loading={actions.deleting}
        onConfirm={() => void actions.confirmDelete()}
        onClose={actions.closeDelete}
      />
    </div>
  )
}
