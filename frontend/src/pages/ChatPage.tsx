import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react'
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
import { PlanPanel } from '../components/chat/PlanPanel'
import { RoleChainDialog } from '../components/chat/RoleChainDialog'
import { AttachmentViewer } from '../components/chat/AttachmentViewer'
import { ChatFilesPanel } from '../components/chat/ChatFilesPanel'
import { WorkspaceFilePreviewer } from '../components/projects/WorkspaceFilePreviewer'
import { AutomationsLauncher } from '../components/automations/AutomationsLauncher'
import { ToolConfirmDialog } from '../components/ui/ToolConfirmDialog'
import { ProjectPickerDialog } from '../components/chat/ProjectPickerDialog'
import { SplitPane } from '../components/chat/SplitPane'
import { FlowHeader } from '../components/flow/FlowHeader'
import { UserPresetManagerModal } from '../components/userPresets/UserPresetManagerModal'
import { useShell } from '../components/layout/ShellContext'
import { ArrowDownIcon } from '../components/ui/Icons'
import { Button } from '../components/ui/Button'
import { Modal } from '../components/ui/Modal'
import { useAutoScroll } from '../hooks/useAutoScroll'
import { DEFAULT_CONFIRM_TEMP_ALLOW_MINUTES } from '../lib/toolConfirmArgs'
import { useBranches } from '../hooks/useBranches'
import { useChatStreams } from '../hooks/useChatStream'
import { useClientSearchBridge } from '../hooks/useClientSearchBridge'
import { useToolConfirmations } from '../hooks/useToolConfirmations'
import {
  attachmentsApi,
  branchesApi,
  classifyIncomingMessage,
  conversationsApi,
  secretsApi,
} from '../api/endpoints'
import { SecretGuardDialog } from '../components/chat/SecretGuardDialog'
import { streamBranchMessage } from '../api/stream'
import { useChatTabs } from '../hooks/useChatTabs'
import { useChatFilesPanel } from '../hooks/useChatFilesPanel'
import { useConversation } from '../hooks/useConversation'
import { useConversationActions } from '../hooks/useConversationActions'
import { useConversationAttachments } from '../hooks/useConversationAttachments'
import { useConversationCache } from '../hooks/useConversationCache'
import { useConversationContext } from '../hooks/useConversationContext'
import { useConversationUsage } from '../hooks/useConversationUsage'
import { useFlowActions } from '../hooks/useFlowActions'
import { useFlowVoice } from '../hooks/useFlowVoice'
import { useStopAndSend } from '../hooks/useStopAndSend'
import { useMessages } from '../hooks/useMessages'
import { usePlanApproval } from '../hooks/usePlanApproval'
import { useProject } from '../hooks/useProject'
import { useSplitPane } from '../hooks/useSplitPane'
import { useImageModels } from '../hooks/useImageModels'
import { useWorkspaceFiles } from '../hooks/useWorkspaceFiles'
import { useLanguage } from '../i18n/LanguageProvider'
import { findPreset } from '../lib/conversations'
import { freeAttachments } from '../lib/attachments'
import type {
  AttachmentRead,
  LineRange,
  Message,
  MessageRefineMode,
  MessageRefineResult,
  SecretFinding,
  WorkspaceFile,
} from '../api/types'
import {
  anchorScrollTop,
  chatScrollStorageKey,
  restorePlan,
  softRevealScrollTop,
  type ChatScrollPosition,
} from '../lib/chatScroll'
import {
  CHAT_DRAFT_DEBOUNCE_MS,
  readDraft,
  writeDraft,
} from '../lib/chatDraft'
import { nextTabAfterClose } from '../lib/chatTabs'
import { cn } from '../lib/cn'
import { chatExportMarkdown, fetchChatMessages, sanitizeFilename } from '../lib/chatExport'
import { persistAutoScroll, readAutoScroll } from '../lib/chatPrefs'
import { effectiveChatProvider } from '../lib/providers'
import { useAuth } from '../auth/AuthContext'
import { useWorkspace } from '../workspace/WorkspaceContext'

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function ChatPage(): JSX.Element {
  const { t } = useTranslation()
  const { conversationId } = useParams<{ conversationId: string }>()
  const navigate = useNavigate()
  const { openSidebar } = useShell()
  const { user } = useAuth()
  const {
    models,
    autoRouting,
    modelsLoading,
    agents: catalogAgents,
    presets,
    userPresets,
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
  const attachments = useConversationAttachments(conversationId)
  const [attachUploadError, setAttachUploadError] = useState<string | null>(null)
  const chatTabs = useChatTabs(user?.id ?? null)
  const splitPane = useSplitPane(user?.id ?? null, chatTabs.tabs, conversationId)
  const usage = useConversationUsage(conversationId, conversation?.message_count)
  const contextState = useConversationContext(
    conversationId,
    conversation?.message_count,
    conversation?.model,
  )
  const projectState = useProject(conversation?.project_id ?? undefined)
  const workspaceFiles = useWorkspaceFiles(conversation?.project_id ?? '')
  const messages = useMessages(conversationId, conversationCache)
  const branchesState = useBranches(conversationId)
  // Per-chat stream manager: switching the active chat never aborts a stream
  // running in another chat. Render the active chat's stream state only.
  const streams = useChatStreams(user?.id ?? null)
  const stream = streams.get(conversationId)
  useClientSearchBridge(Boolean(stream.streaming), user?.id ?? null)
  // Draft attachments are shown in the composer only if they were added in the
  // current view session; older free attachments stay in "Файлы чата" (BUG-028).
  const sessionStartedAtRef = useRef(Date.now())
  useEffect(() => {
    sessionStartedAtRef.current = Date.now()
  }, [conversationId])
  const composerAttachments = useMemo(
    () =>
      freeAttachments(attachments.attachments).filter(
        (attachment) => new Date(attachment.created_at).getTime() >= sessionStartedAtRef.current,
      ),
    [attachments.attachments, conversationId],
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
    [chatTabs.tabs, chatTabs.close, conversationId, navigate],
  )
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)
  const actions = useConversationActions({
    conversation,
    apply,
    resetStream: () => streams.reset(conversationId),
    onDeleted: handleCloseTab,
  })
  const handleExportChat = useCallback(async (): Promise<void> => {
    if (!conversation || exporting) {
      return
    }
    setExporting(true)
    setExportError(null)
    try {
      const messages = await fetchChatMessages(conversation.id)
      const markdown = chatExportMarkdown({
        title: conversation.title || t('common.untitled'),
        exportedAt: new Date(),
        messages,
        attachments: attachments.attachments,
      })
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
      triggerBlobDownload(blob, `${sanitizeFilename(conversation.title || 'chat')}.md`)
    } catch (caught) {
      setExportError(t('chat.exportError'))
    } finally {
      setExporting(false)
    }
  }, [conversation, exporting, t, attachments.attachments])
  const scrollRef = useRef<HTMLDivElement>(null)
  const restoreHandledRef = useRef<string | null>(null)
  const belongsRef = useRef(false)
  const lastScrollTopRef = useRef(0)
  const settingsScrollRef = useRef<number | null>(null)
  const revealSequenceRef = useRef<number | null>(null)
  const saveTimerRef = useRef<number | null>(null)
  const [draft, setDraft] = useState('')
  const [viewingAttachment, setViewingAttachment] = useState<AttachmentRead | null>(null)
  const [viewingAttachmentLines, setViewingAttachmentLines] = useState<LineRange | undefined>(
    undefined,
  )
  const [citationWorkspaceFile, setCitationWorkspaceFile] = useState<WorkspaceFile | null>(null)
  const [citationWorkspaceLines, setCitationWorkspaceLines] = useState<LineRange | undefined>(
    undefined,
  )
  const [roleChainOpen, setRoleChainOpen] = useState(false)
  const [secretPrompt, setSecretPrompt] = useState<{
    content: string
    findings: SecretFinding[]
    options: { clearDraft?: boolean }
  } | null>(null)
  const [branchNotice, setBranchNotice] = useState<string | null>(null)
  const [midTurnChoice, setMidTurnChoice] = useState<{
    content: string
    parentMessageId: string
    title: string | null
    sequence: number
  } | null>(null)
  const [pendingAttachments, setPendingAttachments] = useState<AttachmentRead[]>([])
  const filesPanel = useChatFilesPanel(conversationId ?? null, conversation?.mode === 'flow')
  const [waitingSend, setWaitingSend] = useState<{
    content: string
    conversationId: string
    sequence: number
  } | null>(null)
  const [openBranchId, setOpenBranchId] = useState<string | null>(null)
  const [chatDragActive, setChatDragActive] = useState(false)
  const chatDragDepthRef = useRef(0)

  // Per-user composer draft memory. `draftRef` mirrors the live value so async
  // flushes (chat switch, unmount) can persist exactly what was in the field;
  // `draftTimerRef` throttles the per-keystroke write to localStorage.
  const draftUserId = user?.id ?? null
  const draftRef = useRef('')
  draftRef.current = draft
  const draftUserIdRef = useRef(draftUserId)
  draftUserIdRef.current = draftUserId
  const draftTimerRef = useRef<number | null>(null)

  // Debounce the write so fast typing does not hammer localStorage, then keep
  // the value for this chat under its own key. `writeDraft` drops empty values.
  const updateDraft = useCallback(
    (value: string): void => {
      setDraft(value)
      if (!conversationId || !draftUserId) {
        return
      }
      if (draftTimerRef.current !== null) {
        window.clearTimeout(draftTimerRef.current)
      }
      draftTimerRef.current = window.setTimeout(() => {
        draftTimerRef.current = null
        writeDraft(draftUserId, conversationId, value)
      }, CHAT_DRAFT_DEBOUNCE_MS)
    },
    [conversationId, draftUserId],
  )

  // Clear the field and immediately remove this chat's draft (send or reset).
  const resetDraft = useCallback((): void => {
    setDraft('')
    if (draftTimerRef.current !== null) {
      window.clearTimeout(draftTimerRef.current)
      draftTimerRef.current = null
    }
    if (conversationId && draftUserId) {
      writeDraft(draftUserId, conversationId, '')
    }
  }, [conversationId, draftUserId])
  const [projectOpen, setProjectOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [managePresetsOpen, setManagePresetsOpen] = useState(false)
  const imageModels = useImageModels(settingsOpen, conversation?.provider_profile_id ?? null)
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
    setDraft: updateDraft,
    lastAssistant,
  })
  const flow = useFlowActions({
    conversation,
    apply,
    resetStream: () => streams.reset(conversationId),
    reloadConversation: reload,
    reloadMessages: messages.reload,
    onReset: () => {
      voice.stopRecognition()
      voice.stopSpeaking()
      resetDraft()
    },
  })
  const handlePromoteMessage = useCallback(
    (message: Message): void => {
      flow.openPromote(message.id)
    },
    [flow.openPromote],
  )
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
        provider: chatProvider?.kind ?? 'openai_compatible',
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
  const { atBottom, scrollToBottom, scrollToPosition } = useAutoScroll(
    scrollRef,
    scrollKey,
    autoScroll,
  )

  // Find the message at the top edge of the viewport and how far its top edge
  // sits from the container top, used as the anchor for restoring this chat's
  // scroll position on the next open. Keeping the offset reproduces the exact
  // position instead of snapping that message to the top (which shifted the view
  // by up to one message height and looked like a "random middle").
  const firstVisibleAnchor = useCallback((): {
    sequence: number
    offset: number
  } | null => {
    const container = scrollRef.current
    if (!container) {
      return null
    }
    const containerTop = container.getBoundingClientRect().top
    for (const node of container.querySelectorAll<HTMLElement>('[data-message-sequence]')) {
      const top = node.getBoundingClientRect().top - containerTop
      if (node.getBoundingClientRect().bottom >= containerTop) {
        return { sequence: Number(node.getAttribute('data-message-sequence')), offset: top }
      }
    }
    return null
  }, [])

  const persistPosition = useCallback((): void => {
    // Only save when the list actually shows this chat's messages; during a
    // switch the container briefly still shows the previous chat and would
    // otherwise overwrite this chat's saved position with a random one.
    if (!belongsRef.current) {
      return
    }
    const key = chatScrollStorageKey(autoScrollUserId, conversationId ?? '')
    const container = scrollRef.current
    if (!conversationId || !key || !container) {
      return
    }
    const anchor = firstVisibleAnchor()
    const position: ChatScrollPosition = {
      anchorSequence: anchor?.sequence ?? null,
      anchorOffset: anchor?.offset ?? null,
      scrollTop: container.scrollTop,
      savedAt: Date.now(),
    }
    try {
      window.localStorage.setItem(key, JSON.stringify(position))
    } catch {
      // Private mode or a disabled storage must not break scrolling.
    }
  }, [autoScrollUserId, conversationId, firstVisibleAnchor])

  // Throttle position saves while the user scrolls so reopening the chat (or
  // switching away) returns to the same place without hammering localStorage.
  const schedulePositionSave = useCallback((): void => {
    if (saveTimerRef.current !== null) {
      return
    }
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null
      persistPosition()
    }, 250)
  }, [persistPosition])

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
    // Load this chat's saved draft. The outgoing draft is persisted by the
    // cleanup effect below (which runs first on a switch), so this never
    // overwrites the previous chat's value with the new chat's read.
    setDraft(conversationId && draftUserId ? readDraft(draftUserId, conversationId) : '')
    actions.clearActionError()
    setAttachUploadError(null)
    setProjectOpen(false)
    setSettingsOpen(false)
    setOpenBranchId(null)
    revealSequenceRef.current = null
    restoreHandledRef.current = null
    belongsRef.current = false
    // The outgoing chat's position is already saved by the cleanup effect above.
    // Do not force a bottom scroll here: it would fire a scroll event that can
    // persist a "bottom" position before the restore effect reads the saved one.
    // The restore effect bottoms out on its own for chats without a saved spot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId])

  // Persist the current chat's position when switching away or unmounting so a
  // later reopen lands where the user stopped; also flush any pending save and
  // the outgoing composer draft before the chat id changes or the page closes.
  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current)
        saveTimerRef.current = null
      }
      persistPosition()
      if (draftTimerRef.current !== null) {
        window.clearTimeout(draftTimerRef.current)
        draftTimerRef.current = null
      }
      if (conversationId && draftUserIdRef.current) {
        writeDraft(draftUserIdRef.current, conversationId, draftRef.current)
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId])

  // Track scrolls for the active chat and remember the position (throttled).
  // `conversation?.id` flips from undefined to a value when the message list
  // actually mounts, so the listener attaches at the right time even when the
  // chat was not cached (first render skips the loaded branch).
  useEffect(() => {
    const container = scrollRef.current
    if (!container) {
      return
    }
    const handleScroll = (): void => {
      lastScrollTopRef.current = container.scrollTop
      schedulePositionSave()
    }
    container.addEventListener('scroll', handleScroll, { passive: true })
    return () => container.removeEventListener('scroll', handleScroll)
  }, [conversation?.id, conversationId, schedulePositionSave])

  // Opening settings can remount the message list (its scroll resets to top).
  // Flush the current position on open, and re-enable the one-shot restore on
  // close so the user lands exactly where they were.
  const openSettings = useCallback((): void => {
    // Capture the exact scroll offset before the modal can remount/reset the
    // message list, so closing settings can return to it.
    settingsScrollRef.current = scrollRef.current?.scrollTop ?? null
    setSettingsOpen(true)
  }, [])

  useEffect(() => {
    if (settingsOpen) {
      return
    }
    restoreHandledRef.current = null
    const saved = settingsScrollRef.current
    settingsScrollRef.current = null
    if (saved === null) {
      return
    }
    const timer = window.setTimeout(() => {
      const container = scrollRef.current
      if (!container) {
        return
      }
      container.scrollTop = saved
      const applied = container.scrollTop
      // Re-apply after layout in case the list was still measuring.
      window.requestAnimationFrame(() => {
        const again = scrollRef.current
        if (again && again.scrollTop === applied) {
          again.scrollTop = saved
        }
      })
    }, 0)
    return () => window.clearTimeout(timer)
  }, [settingsOpen])

  // Restore the saved position once the first page of messages has loaded.
  // Runs once per chat; a missing position keeps the default bottom behaviour.
  useEffect(() => {
    if (!conversationId) {
      return
    }
    const container = scrollRef.current
    if (!container) {
      return
    }
    if (messages.loading || (messages.items.length === 0 && !stream.optimisticUser)) {
      return
    }
    // While switching chats the hook briefly exposes the previous chat's
    // messages; restoring now would mark this chat as done at a stale scroll
    // position ("random middle"). Wait until the list belongs to this chat.
    if (
      messages.items.length > 0 &&
      messages.items[0]?.conversation_id !== conversationId
    ) {
      return
    }
    belongsRef.current = true
    const key = chatScrollStorageKey(autoScrollUserId, conversationId)
    const firstLoad = restoreHandledRef.current !== conversationId
    if (firstLoad) {
      restoreHandledRef.current = conversationId
    }
    let position: ChatScrollPosition | null = null
    if (key) {
      try {
        const raw = window.localStorage.getItem(key)
        if (raw) {
          position = JSON.parse(raw) as ChatScrollPosition
        }
      } catch {
        position = null
      }
    }
    const loadedAnchors = new Set(messages.items.map((message) => message.sequence))
    // On a re-run (e.g. the list was remounted while settings were open) only
    // restore when the container jumped to the top despite a saved position
    // below; a deliberate top position has scrollTop 0 too, but restorePlan
    // then anchors to the first message anyway, so it is harmless.
    if (!firstLoad && !(container.scrollTop === 0 && lastScrollTopRef.current > 0)) {
      return
    }
    const plan = restorePlan(position, loadedAnchors)
    const applyPlan = (): void => {
      if (plan.kind === 'anchor') {
        const target = container.querySelector<HTMLElement>(
          `[data-message-sequence="${plan.sequence}"]`,
        )
        if (target) {
          // Restore through useAutoScroll so its "follow the bottom" flag is
          // cleared; otherwise a later autoscroll revision would snap the list
          // back to the bottom and undo the restore.
          if (plan.offset !== null) {
            const currentTop =
              target.getBoundingClientRect().top - container.getBoundingClientRect().top
            scrollToPosition(anchorScrollTop(currentTop, container.scrollTop, plan.offset), 'auto')
          } else {
            target.scrollIntoView({ block: 'start', behavior: 'auto' })
          }
          return
        }
        scrollToPosition(position?.scrollTop ?? 0, 'auto')
        return
      }
      if (plan.kind === 'scrollTop') {
        scrollToPosition(plan.scrollTop, 'auto')
        return
      }
      scrollToBottom('auto')
    }
    applyPlan()
    // Late layout (markdown, images, fonts) can grow the list after this effect
    // runs, leaving the scroll at the top. Re-apply once on the next frame and
    // shortly after, unless the user scrolled in the meantime.
    const appliedTop = container.scrollTop
    const reapply = (): void => {
      if (container.scrollTop !== appliedTop) {
        return
      }
      applyPlan()
    }
    const raf = window.requestAnimationFrame(reapply)
    const settleTimer = window.setTimeout(reapply, 150)
    return () => {
      window.cancelAnimationFrame(raf)
      window.clearTimeout(settleTimer)
    }
    // `conversation?.id` flips from undefined when the loaded branch mounts, so
    // the restore also runs for a cached chat opened directly.
  }, [
    autoScrollUserId,
    conversation?.id,
    conversationId,
    messages.items,
    messages.loading,
    stream.optimisticUser,
    settingsOpen,
  ])

  // Soft-focus the just-sent message: bring it (and the reply start under it)
  // into view in the lower portion without pinning to the absolute bottom, so
  // the user can scroll below while the answer streams in.
  useEffect(() => {
    const sent = stream.optimisticUser
    if (!sent || revealSequenceRef.current === sent.sequence) {
      return
    }
    revealSequenceRef.current = sent.sequence
    const container = scrollRef.current
    if (!container) {
      return
    }
    const target = container.querySelector<HTMLElement>(
      `[data-message-sequence="${sent.sequence}"]`,
    )
    if (!target) {
      return
    }
    // Reveal the sent message in the lower portion without pinning to the
    // absolute bottom, so the streaming answer never drags the view down.
    const elementTop =
      target.getBoundingClientRect().top -
      container.getBoundingClientRect().top +
      container.scrollTop
    scrollToPosition(softRevealScrollTop(container.clientHeight, elementTop))
  }, [scrollToPosition, stream.optimisticUser])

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

  useEffect(() => {
    if (conversation?.mode === 'flow') {
      rememberFlow(conversation.id)
    }
  }, [conversation?.id, conversation?.mode, rememberFlow])

  const refreshAfterStream = useCallback(
    async (settledConversationId: string): Promise<void> => {
      // Always refresh the conversation list (title/usage may have changed) and
      // reload this tab's messages/attachments so files a skill generated during
      // the reply appear under the assistant message without a manual refresh.
      // These reloads target the hook's current conversation, so running them
      // even after a tab switch is harmless.
      await Promise.allSettled([reload(), refreshConversations()])
      await Promise.allSettled([messages.reload(), attachments.reload(), workspaceFiles.reload()])
      void settledConversationId
    },
    [attachments.reload, messages.reload, refreshConversations, reload, workspaceFiles.reload],
  )

  const confirmations = useToolConfirmations(conversationId, async () => {
    if (conversationId) {
      await refreshAfterStream(conversationId)
    }
  })

  // Stage 3.2: if a durable run was active when the user left this chat, keep
  // following it from the saved `seq` (or reflect the answer that arrived while
  // away). No-op when the durable queue is disabled or there is nothing saved.
  useEffect(() => {
    if (!conversationId || isFlow) {
      return
    }
    streams.resume(conversationId, {
      onSettled: () => refreshAfterStream(conversationId),
      onPendingTool: (event) => confirmations.add(event, conversationId),
    })
    // Only the active chat matters; resume is idempotent while a run streams.
    // It also re-checks once the signed-in user is known (the storage key needs it).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId, isFlow, user?.id])

  const performSend = useCallback(
    (content: string, sendConversationId: string, lastSequence: number): void => {
      // Move the free attachments onto the message immediately (they leave the
      // composer and show under the optimistic bubble) instead of lingering in
      // the input while the reply streams.
      const movingAttachments = stream.streaming ? [] : composerAttachments
      if (movingAttachments.length > 0) {
        setPendingAttachments(movingAttachments)
      }
      // Soft-focus the sent message instead of pinning to the absolute bottom.
      void streams.send({
        conversationId: sendConversationId,
        content,
        model: '',
        sequence: lastSequence + 1,
        // Stage 3: the durable queue now accepts Flow chats and binds exactly
        // the attachments sent with the turn, so they execute there too.
        queueEligible: true,
        attachmentIds: movingAttachments.map((attachment) => attachment.id),
        onSettled: async () => {
          await refreshAfterStream(sendConversationId)
          if (movingAttachments.length > 0) {
            setPendingAttachments([])
          }
        },
        onPendingTool: (event) => confirmations.add(event, sendConversationId),
      })
    },
    [composerAttachments, confirmations.add, refreshAfterStream, stream.streaming, streams],
  )

  /**
   * Mid-turn input (3.3): while a reply streams, a message classified as a NEW
   * task is run in a separate branch so the main flow is not interrupted or
   * polluted. Classification failure falls back to the usual queue.
   */
  const startMidTurnBranch = useCallback(
    async (content: string, parentMessageId: string, title: string | null): Promise<void> => {
      if (!conversation) {
        return
      }
      const branch = await branchesApi.create(conversation.id, parentMessageId)
      setOpenBranchId(branch.id)
      const controller = new AbortController()
      try {
        await streamBranchMessage(
          branch.id,
          content,
          conversation.model ?? '',
          {},
          controller.signal,
        )
      } catch {
        // A branch failure never affects the main stream; the branch shows its error.
      } finally {
        await branchesState.reload()
        setBranchNotice(title || null)
        window.setTimeout(() => setBranchNotice(null), 6000)
      }
    },
    [branchesState, conversation],
  )

  const deliverContent = useCallback(
    (rawContent: string, options: { clearDraft?: boolean } = {}): void => {
      if (!conversation) {
        return
      }
      const content = rawContent.trim()
      if (!content) {
        return
      }
      const sendConversationId = conversation.id
      const lastSequence = messages.items[messages.items.length - 1]?.sequence ?? 0
      voice.stopRecognition()
      if (options.clearDraft) {
        resetDraft()
      }
      actions.clearActionError()
      // Files still uploading/extracting must not reach the model without context:
      // hold the message and send it automatically once processing finishes.
      const waitingFiles =
        Boolean(attachments.attachingId) ||
        freeAttachments(attachments.attachments).some(
          (attachment) => attachment.extract_status === 'pending',
        )
      if (waitingFiles) {
        setWaitingSend({ content, conversationId: sendConversationId, sequence: lastSequence })
        return
      }
      const parentMessage = messages.items[messages.items.length - 1]
      if (stream.streaming && parentMessage) {
        void (async () => {
          let decision: { intent: 'continue' | 'branch'; confidence: number; branch_title: string | null } | null =
            null
          try {
            decision = await classifyIncomingMessage(
              sendConversationId,
              content,
              conversation?.title ?? '',
            )
          } catch {
            decision = null
          }
          if (decision && decision.intent === 'branch' && decision.confidence >= 0.6) {
            await startMidTurnBranch(content, parentMessage.id, decision.branch_title)
          } else if (decision && decision.confidence < 0.6) {
            // Low confidence: let the user choose instead of guessing (3.3 B3).
            setMidTurnChoice({
              content,
              parentMessageId: parentMessage.id,
              title: decision.branch_title,
              sequence: lastSequence,
            })
          } else {
            performSend(content, sendConversationId, lastSequence)
          }
        })()
        return
      }
      performSend(content, sendConversationId, lastSequence)
    },
    [
      actions,
      attachments.attachingId,
      attachments.attachments,
      conversation,
      messages.items,
      performSend,
      resetDraft,
      startMidTurnBranch,
      stream.streaming,
      voice.stopRecognition,
    ],
  )

  const sendContent = useCallback(
    (rawContent: string, options: { clearDraft?: boolean } = {}): void => {
      if (!conversation) {
        return
      }
      const content = rawContent.trim()
      if (!content) {
        return
      }
      void (async () => {
        try {
          const scanned = await secretsApi.scan(content)
          if (scanned.findings.length > 0) {
            setSecretPrompt({ content, findings: scanned.findings, options })
            return
          }
        } catch {
          // The backend masks detected secrets as a safety net even if the
          // proactive scan request failed.
        }
        deliverContent(content, options)
      })()
    },
    [conversation, deliverContent],
  )

  const handleSend = useCallback((): void => {
    sendContent(draft, { clearDraft: true })
  }, [draft, sendContent])

  const planApproval = usePlanApproval({
    conversation,
    patchConversation: actions.patchConversation,
    sendMessage: sendContent,
  })

  // "Stop recording, then send": while the mic is live, Enter/Send stops recognition,
  // lets the transcript land in the draft, then sends (never an empty message).
  const { requestStopAndSend } = useStopAndSend({
    draft,
    listening: voice.listening,
    onSend: handleSend,
    stopRecognition: voice.stopRecognition,
  })

  // While a send is waiting for file processing, poll the attachment status and
  // fire the message as soon as nothing is pending anymore.
  useEffect(() => {
    if (!waitingSend) {
      return
    }
    const stillWaiting =
      Boolean(attachments.attachingId) ||
      freeAttachments(attachments.attachments).some(
        (attachment) => attachment.extract_status === 'pending',
      )
    if (!stillWaiting) {
      const pending = waitingSend
      setWaitingSend(null)
      performSend(pending.content, pending.conversationId, pending.sequence)
      return
    }
    const timer = window.setTimeout(() => {
      void attachments.reload()
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [waitingSend, attachments.attachingId, attachments.attachments, attachments.reload, performSend])

  const refreshAfterBranchChange = useCallback((): void => {
    void Promise.allSettled([messages.reload(), branchesState.reload()])
  }, [branchesState, messages])

  const handleRefineMessage = useCallback(
    async (
      message: Message,
      mode: MessageRefineMode,
    ): Promise<MessageRefineResult> => {
      if (!conversation) {
        throw new Error(t('chat.refineFailed'))
      }
      const result = await conversationsApi.refineMessage(conversation.id, message.id, mode)
      const next: Message = {
        ...message,
        content: result.changed ? result.content : message.content,
        input_tokens: message.input_tokens + result.usage.input_tokens,
        output_tokens: message.output_tokens + result.usage.output_tokens,
        cost_rub: message.cost_rub + result.usage.cost_rub,
      }
      if (result.changed && message.parts) {
        next.parts = [
          ...message.parts.filter((part) => part.type !== 'text'),
          { type: 'text', text: result.content },
        ]
      }
      messages.replaceMessage(next)
      return result
    },
    [conversation, messages, t],
  )

  const handleCreateBranch = useCallback(
    (message: Message): void => {
      if (!conversation) {
        return
      }
      void (async () => {
        try {
          const branch = await branchesApi.create(conversation.id, message.id)
          setOpenBranchId(branch.id)
          await branchesState.reload()
        } catch {
          // Branch creation failed; leave the list untouched.
        }
      })()
    },
    [branchesState, conversation],
  )

  const handleDownloadAttachment = useCallback(
    (attachment: AttachmentRead): void => {
      if (!conversationId) {
        return
      }
      void attachmentsApi
        .download(conversationId, attachment.id)
        .then((blob) => triggerBlobDownload(blob, attachment.name))
        .catch(() => {
          // The hook surfaces attachment errors; a failed download is non-fatal.
        })
    },
    [conversationId],
  )

  // Opening an attachment just shows the viewer. The files panel keeps its
  // persisted open/closed state (no forced collapse), so closing the viewer
  // returns to the same layout the user had.
  const handleViewAttachment = useCallback(
    (attachment: AttachmentRead, range?: LineRange): void => {
      setCitationWorkspaceFile(null)
      setCitationWorkspaceLines(undefined)
      setViewingAttachmentLines(range)
      setViewingAttachment(attachment)
    },
    [],
  )

  const handleOpenWorkspaceFile = useCallback(
    (file: WorkspaceFile, range?: LineRange): void => {
      setViewingAttachment(null)
      setViewingAttachmentLines(undefined)
      setCitationWorkspaceLines(range)
      setCitationWorkspaceFile(file)
    },
    [],
  )

  const handleCloseCitationWorkspaceFile = useCallback((): void => {
    setCitationWorkspaceFile(null)
    setCitationWorkspaceLines(undefined)
  }, [])

  const handleDownloadWorkspaceFile = useCallback(
    (file: WorkspaceFile): void => {
      void workspaceFiles
        .download(file)
        .then((blob) => triggerBlobDownload(blob, file.name))
        .catch(() => {
          // The workspace hook surfaces the error; a failed download is non-fatal.
        })
    },
    [workspaceFiles],
  )

  const handleUploadAttachment = useCallback(
    async (file: File): Promise<boolean> => {
      setAttachUploadError(null)
      // Use the callback instead of reading attachments.error from this stale
      // closure: the state set after the failed await was not visible here, so
      // upload failures used to be silently swallowed.
      return await attachments.upload(file, (message) => setAttachUploadError(message))
    },
    [attachments, setAttachUploadError],
  )

  const handleChatDragOver = useCallback((event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
  }, [])

  const handleChatDragEnter = useCallback((event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
    chatDragDepthRef.current += 1
    setChatDragActive(true)
  }, [])

  const handleChatDragLeave = useCallback((event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
    chatDragDepthRef.current = Math.max(0, chatDragDepthRef.current - 1)
    if (chatDragDepthRef.current === 0) {
      setChatDragActive(false)
    }
  }, [])

  const handleChatDrop = useCallback(
    (event: DragEvent<HTMLDivElement>): void => {
      if (event.defaultPrevented) {
        return
      }
      event.preventDefault()
      chatDragDepthRef.current = 0
      setChatDragActive(false)
      const files = event.dataTransfer?.files
      if (!files || files.length === 0) {
        return
      }
      void (async () => {
        for (const file of Array.from(files)) {
          await handleUploadAttachment(file)
        }
      })()
    },
    [handleUploadAttachment],
  )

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
      <div className="flex min-h-0 flex-1">
      <div
        id="chat-panel"
        role="tabpanel"
        aria-label={conversation.title || t('common.untitled')}
        tabIndex={-1}
        className="flex min-h-0 min-w-0 flex-1 flex-col"
      >
        {isFlow ? (
          <FlowHeader
          streaming={stream.streaming}
          context={contextState.context}
          notesOpen={flow.notesOpen}
          onOpenNotes={flow.openNotes}
          onRequestReset={flow.requestReset}
          onOpenSettings={openSettings}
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
          usage={usage.usage}
          context={contextState.context}
          onOpenProject={() => setProjectOpen(true)}
          onOpenSettings={openSettings}
          onOpenSidebar={openSidebar}
          onPatch={actions.patchConversation}
          onExport={() => void handleExportChat()}
          onRequestDelete={actions.requestDelete}
          onOpenSplit={() => (splitPane.open ? splitPane.closeSplit() : splitPane.openSplit())}
          canSplit={splitPane.available.length > 0}
          splitOpen={splitPane.open}
          filesOpen={filesPanel.open}
          onToggleFiles={filesPanel.toggle}
          automations={<AutomationsLauncher conversationId={conversation.id} />}
        />
      )}

      {actions.actionError || flow.error || exportError ? (
        <ChatActionError
          message={actions.actionError ?? flow.error ?? exportError ?? ''}
          onDismiss={() => {
            actions.clearActionError()
            flow.clearError()
            setExportError(null)
          }}
        />
      ) : null}

      <AttachmentViewer
        conversationId={conversation.id}
        attachment={viewingAttachment}
        initialLines={viewingAttachmentLines}
        onClose={() => {
          setViewingAttachment(null)
          setViewingAttachmentLines(undefined)
        }}
        onDownload={handleDownloadAttachment}
      />
      {conversation.project_id && citationWorkspaceFile ? (
        <WorkspaceFilePreviewer
          projectId={conversation.project_id}
          file={citationWorkspaceFile}
          files={workspaceFiles.files}
          initialLines={citationWorkspaceLines}
          onOpenFile={(file) => {
            setCitationWorkspaceLines(undefined)
            setCitationWorkspaceFile(file)
          }}
          onClose={handleCloseCitationWorkspaceFile}
          onDownload={handleDownloadWorkspaceFile}
        />
      ) : null}

      <div
        className={cn(
          'relative min-h-0 flex-1',
          chatDragActive && 'ring-2 ring-inset ring-accent/70',
        )}
        onDragOver={handleChatDragOver}
        onDragEnter={handleChatDragEnter}
        onDragLeave={handleChatDragLeave}
        onDrop={handleChatDrop}
      >
        {branchNotice !== null ? (
          <div className="pointer-events-none absolute left-1/2 top-3 z-30 -translate-x-1/2 rounded-full border border-accent/30 bg-surface/95 px-3 py-1.5 text-xs text-accent-soft shadow-lg">
            {t('chat.branchDone')}
            {branchNotice ? `: ${branchNotice}` : ''}
          </div>
        ) : null}
        {chatDragActive ? (
          <div className="pointer-events-none absolute inset-3 z-20 flex items-center justify-center rounded-2xl border-2 border-dashed border-accent bg-app/70 text-sm font-medium text-accent-soft">
            {t('attach.dropActive')}
          </div>
        ) : null}
        <div ref={scrollRef} className="h-full overflow-y-auto overscroll-contain">
          <PlanPanel
            steps={conversation.plan ?? []}
            planMode={!!conversation.plan_mode}
            approving={planApproval.approving}
            onApprovePlan={planApproval.approve}
          />
          <MessageList
            messages={messages.items}
            loading={messages.loading}
            hasMore={messages.hasMore}
            loadingOlder={messages.loadingOlder}
            loadError={messages.error}
            onRetry={() => void messages.reload()}
            onLoadOlder={() => void messages.loadOlder()}
            optimisticUser={stream.optimisticUser}
            optimisticPending={!stream.acknowledged}
            streaming={stream.streaming}
            streamText={stream.text}
            parts={stream.parts}
            runStage={stream.runStage}
            reasoning={stream.reasoning}
            tool={stream.tool}
            tools={stream.tools}
            streamError={stream.error}
            stopped={stream.stopped}
            onSuggestion={(suggestion) => {
              updateDraft(suggestion)
              window.setTimeout(() => document.getElementById('composer')?.focus(), 0)
            }}
            onPromoteMessage={isFlow ? handlePromoteMessage : undefined}
            onCreateBranch={isFlow ? undefined : handleCreateBranch}
            branches={branchesState.branches}
            openBranchId={openBranchId}
            conversationId={conversation.id}
            model={conversation.model ?? ''}
            onBranchChanged={refreshAfterBranchChange}
            onRefineMessage={handleRefineMessage}
            attachments={attachments.attachments}
            workspaceFiles={workspaceFiles.files}
            queued={stream.queue}
            onCancelQueued={(id) => streams.cancelQueueItem(conversationId, id)}
            onViewAttachment={handleViewAttachment}
            onOpenWorkspaceFile={handleOpenWorkspaceFile}
            onAttachmentsChanged={() => void attachments.reload()}
            pendingAttachments={pendingAttachments}
            emptyTitle={isFlow ? t('flow.emptyTitle') : undefined}
            emptyDescription={isFlow ? t('flow.emptyDescription') : undefined}
          />
        </div>

        {!atBottom ? (
          <button
            type="button"
            onClick={() => scrollToBottom()}
            aria-label={t('chat.scrollToLatest')}
            className="absolute bottom-4 right-4 z-10 flex h-10 w-10 items-center justify-center rounded-full border border-line bg-surface-muted/95 text-content-muted shadow-panel backdrop-blur transition-colors hover:bg-surface-muted hover:text-content-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <ArrowDownIcon className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      {waitingSend ? (
        <p
          role="status"
          className="mx-auto w-full max-w-3xl px-3 pt-1 text-[12px] text-amber-200/90 sm:px-6"
        >
          {t('composer.waitingFiles')}
        </p>
      ) : null}

      <SecretGuardDialog
        open={secretPrompt !== null}
        content={secretPrompt?.content ?? ''}
        findings={secretPrompt?.findings ?? []}
        onCancel={() => setSecretPrompt(null)}
        onSend={(sanitized) => {
          const prompt = secretPrompt
          setSecretPrompt(null)
          if (prompt) {
            deliverContent(sanitized, prompt.options)
          }
        }}
      />

      <ToolConfirmDialog
        open={confirmations.current !== null}
        skill={confirmations.current?.skill_key ?? ''}
        summary={confirmations.current?.summary}
        arguments={confirmations.current?.arguments ?? null}
        status={confirmations.current?.status}
        result={confirmations.current?.result}
        detail={confirmations.current?.detail}
        error={confirmations.error}
        danger={confirmations.current?.skill_key === 'delete_file'}
        loading={confirmations.busy}
        rememberScope={conversation?.project_id ? 'project' : 'conversation'}
        remembering={confirmations.busy}
        onApprove={() => void confirmations.resolve(true)}
        onApproveRemember={() =>
          void confirmations.resolve(true, {
            remember: conversation?.project_id ? 'project' : 'conversation',
          })
        }
        onApproveTurn={() => void confirmations.resolve(true, { remember: 'turn' })}
        tempAllowMinutes={DEFAULT_CONFIRM_TEMP_ALLOW_MINUTES}
        onReject={() => void confirmations.resolve(false)}
        onDismiss={confirmations.dismiss}
      />

      <Composer
        value={draft}
        onChange={updateDraft}
        onSend={handleSend}
        onStop={() => {
          if (!conversationId) {
            return
          }
          streams.stop(conversationId, {
            onSettled: () => refreshAfterStream(conversationId),
          })
        }}
        streaming={stream.streaming}
        queue={stream.queue}
        micVisible={isFlow}
        micSupported={voice.recognitionSupported}
        listening={voice.listening}
        micError={
          voice.recognitionSupported && voice.recognitionErrorKey
            ? t(voice.recognitionErrorKey)
            : null
        }
        onToggleMic={voice.toggleRecognition}
        onStopAndSend={requestStopAndSend}
        canAttach
        attachments={composerAttachments.filter(
          (attachment) => !pendingAttachments.some((pending) => pending.id === attachment.id),
        )}
        detachingId={attachments.detachingId}
        onRetryAttachment={(attachmentId) => {
          void attachments.retryExtract(attachmentId)
        }}
        retryingAttachmentId={
          attachments.attachingId?.startsWith('retry:')
            ? attachments.attachingId.slice('retry:'.length)
            : null
        }
        onDetach={(attachmentId) => {
          void attachments.detach(attachmentId)
        }}
        onDownloadAttachment={handleDownloadAttachment}
        onUploadAttachment={handleUploadAttachment}
        attachUploadError={attachUploadError}
        onClearUploadError={() => setAttachUploadError(null)}
        onOpenRoleChain={() => setRoleChainOpen(true)}
      />

      <RoleChainDialog
        open={roleChainOpen}
        conversationId={conversation.id}
        onClose={() => setRoleChainOpen(false)}
        onFinished={() => {
          void messages.reload()
          void reload()
          void branchesState.reload()
        }}
      />

      <Modal
        open={midTurnChoice !== null}
        onClose={() => setMidTurnChoice(null)}
        title={t('chat.midTurnTitle')}
        description={t('chat.midTurnQuestion')}
        size="sm"
        footer={
          midTurnChoice ? (
            <>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  const choice = midTurnChoice
                  setMidTurnChoice(null)
                  performSend(choice.content, conversation.id, choice.sequence)
                }}
              >
                {t('chat.midTurnQueue')}
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  const choice = midTurnChoice
                  setMidTurnChoice(null)
                  void startMidTurnBranch(choice.content, choice.parentMessageId, choice.title)
                }}
              >
                {t('chat.midTurnBranch')}
              </Button>
            </>
          ) : null
        }
      >
        {midTurnChoice?.title ? (
          <p className="text-xs text-content-muted">{midTurnChoice.title}</p>
        ) : null}
      </Modal>

      <ChatDialogs
        conversation={conversation}
        isFlow={isFlow}
        actions={actions}
        flow={flow}
      />

      {!isFlow ? (
        <ProjectPickerDialog
          open={projectOpen}
          conversation={conversation}
          projects={projects}
          onClose={() => setProjectOpen(false)}
          onSaved={(updated) => {
            apply(updated)
            replaceConversation(updated)
            void refreshConversations()
          }}
        />
      ) : null}

      <ChatSettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        conversation={conversation}
        models={chatModels}
        autoRouting={autoRouting}
        modelsLoading={chatProvider ? false : modelsLoading}
        imageModels={imageModels.items}
        imageModelsLoading={imageModels.loading}
        imageModelsError={imageModels.error}
        onReloadImageModels={imageModels.reload}
        providerProfiles={providerProfiles}
        preset={chatPreset ?? null}
        presets={presets}
        userPresets={userPresets}
        onManagePresets={() => setManagePresetsOpen(true)}
        projectAgents={projectState.project?.agents ?? []}
        catalogAgents={catalogAgents}
        streaming={stream.streaming}
        autoScroll={autoScroll}
        flowMode={isFlow}
        speechEnabled={voice.speechEnabled}
        speechSupported={voice.synthesisSupported}
        onToggleSpeech={voice.toggleSpeech}
        voices={voice.voices}
        voiceLanguage={language}
        serverVoices={voice.serverVoices}
        serverVoicesLoading={voice.serverVoicesLoading}
        onReloadServerVoices={voice.reloadServerVoices}
        onTestSpeech={voice.speak}
        noticeKey={voice.noticeKey}
        onAutoScroll={handleSetAutoScroll}
        onPatch={actions.patchConversation}
        onSaveSummary={actions.saveSummary}
        onCompress={actions.compress}
      />
      <UserPresetManagerModal
        open={managePresetsOpen}
        onClose={() => setManagePresetsOpen(false)}
      />
      </div>
      {filesPanel.open ? (
        <ChatFilesPanel
          open={filesPanel.open}
          onClose={filesPanel.close}
          conversationId={conversationId ?? ''}
          projectId={conversation.project_id ?? null}
          attachments={attachments.attachments}
          attachmentsError={attachments.error}
          attachmentsStuck={attachments.pendingStuck}
          onReloadAttachments={() => attachments.reload()}
          onViewAttachment={handleViewAttachment}
          onDownloadAttachment={handleDownloadAttachment}
          userId={user?.id ?? null}
        />
      ) : null}
      {splitPane.open ? (
        <SplitPane
          activeId={conversationId}
          tabs={chatTabs.tabs}
          secondId={splitPane.secondId}
          onSelect={splitPane.select}
          onClose={splitPane.closeSplit}
          cache={conversationCache}
        />
      ) : null}
      </div>
    </div>
  )
}
