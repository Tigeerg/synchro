import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  AttachmentRead,
  LineRange,
  Message,
  MessagePart,
  StreamToolEvent,
  WorkspaceFile,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber, formatRub, formatTime } from '../../lib/format'
import { useSpeechSynthesis } from '../../hooks/useSpeechSynthesis'
import i18n from '../../i18n'
import type { SupportedLanguage } from '../../i18n/language'
import { speechLocale } from '../../lib/speech'
import { ArrowUpRightIcon, BranchIcon, SparklesIcon, SpeakerIcon, SpeakerOffIcon } from '../ui/Icons'
import { Markdown, type FileMention } from './Markdown'
import { MessageAttachments } from './MessageAttachments'
import { StepsProgress } from './StepsProgress'

interface MessageBubbleProps {
  message: Message
  pending?: boolean
  /** When set (flow chat), shows a "move to project" icon on the message. */
  onPromote?: (message: Message) => void
  /** When set, shows a "branch from this message" icon on the message. */
  onBranch?: (message: Message) => void
  /** Read-only chips for the files that were sent with this message. */
  attachments?: AttachmentRead[]
  /** All attachments of the chat, used to linkify file mentions in the text. */
  allAttachments?: AttachmentRead[]
  /** Conversation the attachments belong to (used for image thumbnails). */
  conversationId?: string
  /** Project files of the chat's project, used to linkify file mentions. */
  workspaceFiles?: WorkspaceFile[]
  /** Opens the file viewer for an attachment chip or citation. */
  onViewAttachment?: (attachment: AttachmentRead, range?: LineRange) => void
  /** Opens the file viewer for a project file mention/citation. */
  onOpenWorkspaceFile?: (file: WorkspaceFile, range?: LineRange) => void
  /** Called after a file version is restored so the chat reloads attachments. */
  onAttachmentsChanged?: () => void
}

export const MessageBubble = memo(function MessageBubble({
  message,
  pending = false,
  onPromote,
  onBranch,
  attachments = [],
  allAttachments,
  conversationId,
  workspaceFiles,
  onViewAttachment,
  onOpenWorkspaceFile,
  onAttachmentsChanged,
}: MessageBubbleProps): JSX.Element {
  const { t } = useTranslation()
  const lang = speechLocale((i18n.language as SupportedLanguage) || 'ru')
  const synthesis = useSpeechSynthesis(lang)
  const isUser = message.role === 'user'
  const totalTokens = message.input_tokens + message.output_tokens
  const hasUsage = totalTokens > 0 || message.cost_rub > 0

  // File names mentioned in an assistant reply become links that open the viewer.
  // Project files win when the same name exists in both the project and the chat
  // attachments; duplicate names are registered only once.
  const fileMentions = useMemo<FileMention[]>(() => {
    if (isUser) {
      return []
    }
    const mentions: FileMention[] = []
    const seen = new Set<string>()
    if (onOpenWorkspaceFile && workspaceFiles && workspaceFiles.length > 0) {
      for (const file of workspaceFiles) {
        if (seen.has(file.name)) {
          continue
        }
        seen.add(file.name)
        mentions.push({
          name: file.name,
          onOpen: (range) => onOpenWorkspaceFile(file, range),
        })
      }
    }
    if (onViewAttachment) {
      const source = allAttachments && allAttachments.length > 0 ? allAttachments : attachments
      for (const attachment of source) {
        if (seen.has(attachment.name)) {
          continue
        }
        seen.add(attachment.name)
        mentions.push({
          name: attachment.name,
          onOpen: (range) => onViewAttachment(attachment, range),
        })
      }
    }
    return mentions
  }, [
    attachments,
    allAttachments,
    isUser,
    onOpenWorkspaceFile,
    onViewAttachment,
    workspaceFiles,
  ])

  // Saved tool steps (message parts) are shown exactly like the live stream:
  // repeated calls of the same skill stay separate, status/summary/detail live
  // in history after reload.
  const savedSteps = useMemo<StreamToolEvent[]>(
    () =>
      (message.steps ?? []).map((step) => ({
        phase: 'done' as const,
        skill: step.skill,
        status: step.status,
        callId: step.id,
        ...(step.summary ? { summary: step.summary } : {}),
        ...(step.detail ? { detail: step.detail } : {}),
      })),
    [message.steps],
  )

  // Ordered parts (2.1.0+): render text blocks and tool steps in the exact
  // order they happened, grouping consecutive tool parts into one StepsProgress.
  const partBlocks = useMemo(() => {
    const blocks: Array<
      { type: 'text'; text: string } | { type: 'tools'; tools: StreamToolEvent[] }
    > = []
    for (const part of (message.parts ?? []) as MessagePart[]) {
      if (part.type === 'text') {
        const text = (part.text ?? '').trim()
        if (!text) {
          continue
        }
        const last = blocks[blocks.length - 1]
        if (last?.type === 'text') {
          last.text = `${last.text}\n\n${text}`
        } else {
          blocks.push({ type: 'text', text })
        }
        continue
      }
      if (!part.skill) {
        continue
      }
      const event: StreamToolEvent = {
        phase: 'done',
        skill: part.skill,
        status: part.status ?? 'ok',
        ...(part.tool_run_id ? { callId: part.tool_run_id } : {}),
        ...(part.summary ? { summary: part.summary } : {}),
        ...(part.detail ? { detail: part.detail } : {}),
      }
      const last = blocks[blocks.length - 1]
      if (last?.type === 'tools') {
        last.tools.push(event)
      } else {
        blocks.push({ type: 'tools', tools: [event] })
      }
    }
    return blocks
  }, [message.parts])

  // Assistant messages (not pending/streaming) get a "speak" toggle that reads the
  // message aloud with the configured engine/voice; a second click stops playback.
  const speakButton =
    !isUser && !pending ? (
      <button
        type="button"
        onClick={() => {
          if (synthesis.speaking) {
            synthesis.stop()
            return
          }
          synthesis.speak(message.content)
        }}
        aria-label={synthesis.speaking ? t('chat.stopSpeaking') : t('chat.speakMessage')}
        title={synthesis.speaking ? t('chat.stopSpeaking') : t('chat.speakMessage')}
        className="-m-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-all hover:bg-accent/10 hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
      >
        {synthesis.speaking ? (
          <SpeakerOffIcon className="h-3.5 w-3.5" />
        ) : (
          <SpeakerIcon className="h-3.5 w-3.5" />
        )}
      </button>
    ) : null

  const promoteButton = onPromote ? (
    <button
      type="button"
      onClick={() => onPromote(message)}
      aria-label={t('flow.promoteMessageAria')}
      title={t('flow.promoteMessageAria')}
      className="-m-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-accent/10 hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <ArrowUpRightIcon className="h-3.5 w-3.5" />
    </button>
  ) : null

  const branchButton = onBranch ? (
    <button
      type="button"
      onClick={() => onBranch(message)}
      aria-label={t('branch.create')}
      title={t('branch.create')}
      className="-m-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-accent/10 hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <BranchIcon className="h-3.5 w-3.5" />
    </button>
  ) : null

  if (isUser) {
    return (
      <article
        data-message-sequence={message.sequence}
        className={cn('flex animate-fade-up justify-end', pending && 'opacity-70')}
        aria-label={t('chat.userMessageAria')}
      >
        <div className="max-w-[88%] sm:max-w-[78%]">
          <div className="rounded-xl rounded-br-sm border border-accent/20 bg-accent/[0.09] px-2.5 py-1.5">
            <p className="whitespace-pre-wrap break-words text-[15px] leading-[1.45] text-content">
              {message.content}
            </p>
          </div>
          {attachments.length > 0 ? (
            <MessageAttachments
              attachments={attachments}
              className="pl-1"
              conversationId={conversationId ?? message.conversation_id}
              onView={onViewAttachment}
              onRestored={onAttachmentsChanged}
            />
          ) : null}
          <div className="mt-1 flex items-center justify-end gap-2 pr-1 text-[10px] text-content-muted">
            {branchButton}
            {promoteButton}
            {pending ? (
              <span>{t('chat.sending')}</span>
            ) : (
              <span>{formatTime(message.created_at)}</span>
            )}
          </div>
        </div>
      </article>
    )
  }

  return (
    <article
      data-message-sequence={message.sequence}
      className="group flex animate-fade-up gap-3"
      aria-label={t('chat.assistantMessageAria')}
    >
      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-line bg-gradient-to-br from-accent/20 to-mint/10 text-accent-soft">
        <SparklesIcon className="h-4 w-4" />
      </div>
      <div className="min-w-0 flex-1">
        {partBlocks.length > 0 ? (
          partBlocks.map((block, index) =>
            block.type === 'text' ? (
              <div key={`part-${index}`} className="px-0.5">
                <Markdown content={block.text} fileMentions={fileMentions} />
              </div>
            ) : (
              <div key={`part-${index}`} className="px-0.5">
                <StepsProgress
                  tools={block.tools}
                  running={false}
                  id={`msg-steps-${message.id}-${index}`}
                />
              </div>
            ),
          )
        ) : (
          <>
            {savedSteps.length > 0 ? (
              <div className="px-0.5">
                <StepsProgress
                  tools={savedSteps}
                  running={false}
                  id={`msg-steps-${message.id}`}
                />
              </div>
            ) : null}
            <div className="px-0.5">
              <Markdown content={message.content} fileMentions={fileMentions} />
            </div>
          </>
        )}
        {attachments.length > 0 ? (
          <MessageAttachments
            attachments={attachments}
            className="pl-1"
            conversationId={conversationId ?? message.conversation_id}
            onView={onViewAttachment}
            onRestored={onAttachmentsChanged}
          />
        ) : null}
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 px-1 text-[10px] text-content-muted">
          {message.model ? <span>{message.model}</span> : null}
          {hasUsage ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{t('chat.tokensCount', { count: formatNumber(totalTokens) })}</span>
              {message.cost_rub > 0 ? (
                <>
                  <span aria-hidden="true">·</span>
                  <span>{formatRub(message.cost_rub)}</span>
                </>
              ) : null}
            </>
          ) : null}
          <span aria-hidden="true">·</span>
          <span>{formatTime(message.created_at)}</span>
          {speakButton}
          {branchButton}
          {promoteButton}
        </div>
      </div>
    </article>
  )
})
