import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  AttachmentRead,
  BranchRead,
  LineRange,
  Message,
  MessagePart,
  StreamToolEvent,
  WorkspaceFile,
} from '../../api/types'
import { branchesByParentMap } from '../../lib/branches'
import { attachmentsByMessage } from '../../lib/attachments'
import { CHAT_SUGGESTION_KEYS } from '../../lib/constants'
import { AlertIcon, ChevronLeftIcon, SparklesIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { BranchCard } from './BranchCard'
import { Markdown } from './Markdown'
import { MessageBubble } from './MessageBubble'
import { MessageParts } from './MessageParts'
import { StepsProgress } from './StepsProgress'
import { TypingIndicator } from './TypingIndicator'
import { ActivityIndicator } from './ActivityIndicator'

interface MessageListProps {
  messages: Message[]
  loading: boolean
  hasMore: boolean
  loadingOlder: boolean
  loadError: string | null
  onRetry: () => void
  onLoadOlder: () => void
  optimisticUser: Message | null
  /** Whether the optimistic user bubble still shows "sending" (not yet acked). */
  optimisticPending?: boolean
  streaming: boolean
  streamText: string
  /** Ordered live parts (text + tool steps), matching saved message parts. */
  parts?: MessagePart[]
  /** `queued` while the durable turn waits for a worker on the server. */
  runStage?: 'queued' | null
  /** Model's separate reasoning/thinking stream (shown collapsed). */
  reasoning?: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  streamError: string | null
  stopped: boolean
  onSuggestion: (text: string) => void
  /** When set (flow chat), lets each message be moved to a project. */
  onPromoteMessage?: (message: Message) => void
  /** When set, shows the "branch from this message" action. */
  onCreateBranch?: (message: Message) => void
  /** Branch spoiler cards to render under their parent messages. */
  branches?: BranchRead[]
  /** Branch forced open (usually the one just created). */
  openBranchId?: string | null
  /** Chat id handed to branch cards for their compose/stream. */
  conversationId?: string
  /** Chat model used by branch cards for streaming. */
  model?: string
  /** Called after a branch streams, merges or deletes so the feed refreshes. */
  onBranchChanged?: () => void
  /** Explicit per-message answer actions (check with critic / rewrite). */
  onRefineMessage?: (
    message: Message,
    mode: import('../../api/types').MessageRefineMode,
  ) => Promise<import('../../api/types').MessageRefineResult>
  /** All attachments of the chat, grouped by message for the bubbles. */
  attachments?: AttachmentRead[]
  emptyTitle?: string
  emptyDescription?: string
  /** Messages queued while a response streams; shown as pending in the feed. */
  queued?: { id: string; content: string }[]
  onCancelQueued?: (id: string) => void
  /** Opens the file viewer for an attachment chip or citation on a message. */
  onViewAttachment?: (attachment: AttachmentRead, range?: LineRange) => void
  /** Project files of the chat's project, used to linkify file mentions. */
  workspaceFiles?: WorkspaceFile[]
  /** Opens the file viewer for a project file mention/citation. */
  onOpenWorkspaceFile?: (file: WorkspaceFile, range?: LineRange) => void
  /** Called after a file version is restored so the chat reloads attachments. */
  onAttachmentsChanged?: () => void
  /** Attachments just sent with the optimistic message (shown immediately). */
  pendingAttachments?: AttachmentRead[]
  /** Read-only mode (split view): no suggestions or branch actions. */
  readOnly?: boolean
}

function MessageListImpl({
  messages,
  loading,
  hasMore,
  loadingOlder,
  loadError,
  onRetry,
  onLoadOlder,
  optimisticUser,
  optimisticPending = true,
  streaming,
  streamText,
  parts = [],
  runStage = null,
  reasoning = '',
  tool,
  tools,
  streamError,
  stopped,
  onSuggestion,
  onPromoteMessage,
  onCreateBranch,
  branches = [],
  openBranchId = null,
  conversationId,
  model,
  onBranchChanged,
  onRefineMessage,
  attachments = [],
  emptyTitle,
  emptyDescription,
  queued = [],
  onCancelQueued,
  onViewAttachment,
  workspaceFiles,
  onOpenWorkspaceFile,
  onAttachmentsChanged,
  pendingAttachments = [],
  readOnly = false,
}: MessageListProps): JSX.Element {
  const { t } = useTranslation()
  const isEmpty = messages.length === 0 && !optimisticUser && !loading && !loadError
  const byParent = useMemo(() => branchesByParentMap(branches), [branches])
  const byMessage = useMemo(() => attachmentsByMessage(attachments), [attachments])

  return (
    <div className="mx-auto w-full max-w-3xl px-3 pb-8 pt-4 sm:px-6">
      {loadError ? (
        <div
          role="alert"
          className="mb-4 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <p>{loadError}</p>
            <button
              type="button"
              onClick={onRetry}
              className="mt-1 font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {t('common.retry')}
            </button>
          </div>
        </div>
      ) : null}

      {hasMore ? (
        <div className="mb-4 flex justify-center">
          <Button size="sm" variant="ghost" onClick={onLoadOlder} loading={loadingOlder}>
            <ChevronLeftIcon className="h-4 w-4 rotate-90" />
            {t('chat.loadOlder')}
          </Button>
        </div>
      ) : null}

      {loading && messages.length === 0 && !optimisticUser ? (
        <div className="space-y-5" aria-label={t('chat.loadingMessages')}>
          {[0, 1, 2].map((index) => (
            <div key={index} className={index % 2 === 0 ? 'flex justify-end' : 'flex gap-3'}>
              {index % 2 === 1 ? (
                <div className="h-8 w-8 shrink-0 animate-pulse rounded-xl bg-elevated/[0.06]" />
              ) : null}
              <div className="w-2/3 space-y-2 rounded-2xl border border-line bg-elevated/[0.05] p-4">
                <div className="h-3 w-full animate-pulse rounded bg-elevated/[0.07]" />
                <div className="h-3 w-4/5 animate-pulse rounded bg-elevated/[0.05]" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {isEmpty ? (
        <EmptyState
          icon={<SparklesIcon className="h-6 w-6" />}
          title={emptyTitle ?? t('chat.emptyTitle')}
          description={emptyDescription ?? t('chat.emptyDescription')}
          action={
            readOnly ? undefined : (
              <div className="flex max-w-xl flex-col gap-2">
                {CHAT_SUGGESTION_KEYS.map((suggestionKey) => {
                  const suggestion = t(suggestionKey)
                  return (
                    <button
                      key={suggestionKey}
                      type="button"
                      onClick={() => onSuggestion(suggestion)}
                      className="rounded-xl border border-line bg-elevated/[0.05] px-3 py-2 text-left text-sm text-content-muted transition-colors hover:border-accent/25 hover:bg-accent/[0.05] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      {suggestion}
                    </button>
                  )
                })}
              </div>
            )
          }
        />
      ) : null}

      <div className="space-y-5">
        {messages
          .filter(
            (message) => !(message.role === 'user' && message.content.startsWith('[система]')),
          )
          .map((message) => {
          const childBranches = byParent.get(message.id) ?? []
          const branchCards = readOnly || childBranches.length === 0 ? null : (
            <div className="space-y-2 pl-10 sm:pl-12">
              {childBranches.map((branch) => (
                <BranchCard
                  key={branch.id}
                  branch={branch}
                  conversationId={conversationId ?? ''}
                  model={model ?? ''}
                  defaultOpen={openBranchId === branch.id}
                  onChanged={onBranchChanged ?? (() => {})}
                />
              ))}
            </div>
          )
          return (
            <div key={message.id} className="message-row">
              <MessageBubble
                message={message}
                onPromote={onPromoteMessage}
                onBranch={onCreateBranch}
                attachments={byMessage[message.id]}
                allAttachments={attachments}
                conversationId={conversationId ?? message.conversation_id}
                workspaceFiles={workspaceFiles}
                onViewAttachment={onViewAttachment}
                onOpenWorkspaceFile={onOpenWorkspaceFile}
                onAttachmentsChanged={onAttachmentsChanged}
                onRefine={readOnly ? undefined : onRefineMessage}
              />
              {branchCards}
            </div>
          )
        })}
        {optimisticUser ? (
          <MessageBubble
            message={optimisticUser}
            pending={optimisticPending}
            attachments={pendingAttachments}
            conversationId={conversationId ?? optimisticUser.conversation_id}
            onViewAttachment={onViewAttachment}
            onAttachmentsChanged={onAttachmentsChanged}
          />
        ) : null}

        {reasoning ? (
          <details className="px-0.5">
            <summary className="cursor-pointer select-none text-[12px] font-medium text-content-muted">
              {t('chat.reasoning')}
            </summary>
            <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap break-words text-[12px] leading-5 text-content-muted">
              {reasoning}
            </pre>
          </details>
        ) : null}

        {streaming || streamText || tool || tools.length > 0 || streamError || stopped ? (
          <div
            className={`flex animate-fade-up gap-3${streaming ? ' streaming-active' : ''}`}
            aria-label={t('chat.assistantMessageAria')}
          >
            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-line bg-gradient-to-br from-accent/20 to-mint/10 text-accent-soft">
              <SparklesIcon className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="space-y-2 px-0.5 py-0.5">
                <ActivityIndicator
                  active={streaming && !streamError}
                  label={
                    runStage === 'queued'
                      ? t('chat.serverQueued')
                      : tools.some((step) => step.status === 'running')
                        ? t('chat.activityTool', {
                            name: tools.find((step) => step.status === 'running')?.skill ?? '',
                          })
                        : !streamText && reasoning
                          ? t('chat.activityThinking')
                          : streamText
                            ? t('chat.activityWriting')
                            : t('chat.activityWorking')
                  }
                />
                {parts.length === 0 && tools.length > 0 ? (
                  <StepsProgress tools={tools} running={streaming} id="stream-progress" />
                ) : null}
              </div>
              {parts.length > 0 ? (
                <MessageParts
                  parts={parts}
                  idPrefix="stream-parts"
                  running={streaming}
                />
              ) : streamText ? (
                <div className="px-0.5">
                  <Markdown content={streamText} />
                </div>
              ) : streamError || stopped || runStage === 'queued' ? null : (
                <div className="px-0.5">
                  <TypingIndicator />
                </div>
              )}
              <div className="space-y-2 px-0.5 py-0.5">

                {streamError ? (
                  <div
                    role="alert"
                    className="mt-2 flex items-start gap-2 rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
                  >
                    <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{streamError}</span>
                  </div>
                ) : null}

                {stopped && !streamError ? (
                  <p className="mt-2 text-xs text-amber-200/90">{t('chat.generationStopped')}</p>
                ) : null}

                {!streaming && streamText && !streamError && !stopped ? (
                  <p className="mt-2 text-xs text-content-muted">{t('chat.draft')}</p>
                ) : null}
              </div>
              {streaming ? (
                <p className="sr-only" role="status" aria-live="polite">
                  {t('chat.typing')}
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        {queued.map((item) => (
          <div key={item.id} className="flex animate-fade-up justify-end">
            <div className="max-w-[85%] rounded-2xl rounded-tr-md border border-dashed border-accent/40 bg-surface/40 px-4 py-2.5 text-[15px] leading-6 text-content opacity-60">
              <div className="whitespace-pre-wrap break-words">{item.content}</div>
              <div className="mt-1 flex items-center gap-2 text-[11px] text-content-muted">
                <span>{t('chat.queued')}</span>
                {onCancelQueued ? (
                  <button
                    type="button"
                    onClick={() => onCancelQueued(item.id)}
                    className="underline underline-offset-2 hover:text-content"
                  >
                    {t('chat.queuedCancel')}
                  </button>
                ) : null}
              </div>
            </div>
          </div>
        ))}
      </div>

      {loadingOlder ? (
        <div className="mt-4 flex justify-center">
          <Spinner size="sm" label={t('chat.loadingHistory')} />
        </div>
      ) : null}
    </div>
  )
}

/**
 * Memoised so typing in the composer (which re-renders ChatPage on every
 * keystroke) does not re-render the whole message list. Callback props are
 * intentionally ignored in the comparison — they are inline arrows recreated on
 * every ChatPage render. Every *data* prop the list renders is compared, so a
 * real change still re-renders (and picks up fresh callbacks).
 */
export const MessageList = memo(MessageListImpl, (prev, next) => {
  const prevKeys = Object.keys(prev) as Array<keyof MessageListProps>
  const nextKeys = Object.keys(next) as Array<keyof MessageListProps>
  if (prevKeys.length !== nextKeys.length) {
    return false
  }
  for (const key of prevKeys) {
    const a = prev[key]
    const b = next[key]
    if (typeof a === 'function' || typeof b === 'function') {
      continue
    }
    if (!Object.is(a, b)) {
      return false
    }
  }
  return true
})
