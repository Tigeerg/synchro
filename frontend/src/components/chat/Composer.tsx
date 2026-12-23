import {
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
} from 'react'
import { useTranslation } from 'react-i18next'
import type { AttachmentRead } from '../../api/types'
import type { QueuedMessage } from '../../hooks/useChatStream'
import { cn } from '../../lib/cn'
import { MAX_MESSAGE_LENGTH } from '../../lib/constants'
import { Button } from '../ui/Button'
import { MicIcon, PaperclipIcon, SendIcon, SparklesIcon, StopIcon, CloseIcon } from '../ui/Icons'
import { AttachChips } from './AttachChips'

interface ComposerProps {
  value: string
  onChange: (value: string) => void
  onSend: () => void
  onStop: () => void
  streaming: boolean
  disabled?: boolean
  micVisible?: boolean
  micSupported?: boolean
  listening?: boolean
  micError?: string | null
  onToggleMic?: () => void
  /** While recording, Enter/Send stops recognition and sends afterwards. */
  onStopAndSend?: () => void
  queue?: QueuedMessage[]
  /** True when this chat belongs to a project — only then can files be attached. */
  canAttach?: boolean
  attachments?: AttachmentRead[]
  detachingId?: string | null
  onDetach?: (attachmentId: string) => void
  onRetryAttachment?: (attachmentId: string) => void
  retryingAttachmentId?: string | null
  onDownloadAttachment?: (attachment: AttachmentRead) => void
  /** Uploads a File to the project and attaches it. If absent (or no project), drag & drop is rejected. */
  onUploadAttachment?: (file: File) => Promise<boolean>
  /** Upload-scoped error surfaced above the composer (e.g. a failed drop upload). */
  attachUploadError?: string | null
  onClearUploadError?: () => void
  /** Opens the role-chain dialog (Куратор → Исполнитель → Ревьюер). */
  onOpenRoleChain?: () => void
}

const MAX_TEXTAREA_HEIGHT = 200

/** True on phones/tablets, where Enter in the composer should insert a newline. */
function prefersCoarsePointer(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  return window.matchMedia('(pointer: coarse)').matches
}

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  disabled = false,
  micVisible = false,
  micSupported = false,
  listening = false,
  micError = null,
  onToggleMic,
  onStopAndSend,
  queue = [],
  canAttach = false,
  attachments = [],
  detachingId = null,
  onDetach,
  onRetryAttachment,
  retryingAttachmentId = null,
  onDownloadAttachment,
  onUploadAttachment,
  attachUploadError = null,
  onClearUploadError,
  onOpenRoleChain,
}: ComposerProps): JSX.Element {
  const { t } = useTranslation()
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const attachInputRef = useRef<HTMLInputElement>(null)
  const [dragActive, setDragActive] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [dropError, setDropError] = useState<string | null>(null)
  const [micNotice, setMicNotice] = useState<string | null>(null)
  const dragDepthRef = useRef(0)
  // "canSend" is the plain typing path: has content and the composer is usable.
  // Not gated on `streaming` so a queued message can still be sent mid-stream.
  const canSend = Boolean(value.trim()) && !disabled
  // Whether the action button / Enter is usable at all (not disabled). While
  // recording we keep it active so it can stop-and-send; it needs content only
  // when not recording.
  const sendDisabled = listening ? disabled : !canSend
  const micLabel = !micSupported
    ? t('flow.voice.micUnsupported')
    : listening
      ? t('flow.voice.micStop')
      : t('flow.voice.micStart')
  const placeholder = streaming
    ? queue.length > 0
      ? t('composer.queueCount', { count: queue.length })
      : t('composer.streamingPlaceholder')
    : t('composer.placeholder')

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) {
      return
    }
    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, MAX_TEXTAREA_HEIGHT)}px`
  }, [value])

  // Auto-hide the transient mic notice a few seconds after it appears.
  useEffect(() => {
    if (!micNotice) {
      return undefined
    }
    const timer = window.setTimeout(() => setMicNotice(null), 4000)
    return () => window.clearTimeout(timer)
  }, [micNotice])

  /**
   * The single place where a send intent is resolved. While recording, Enter or the
   * Send button stops the mic and lets the transcript land in the draft before the
   * message is actually sent (via `onStopAndSend`). Otherwise it sends right away.
   */
  function handleSendIntent(): void {
    if (listening) {
      onStopAndSend?.()
      return
    }
    if (canSend) {
      onSend()
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) {
      return
    }
    // On touch/mobile keyboards Enter adds a newline; sending is via the button.
    if (prefersCoarsePointer()) {
      return
    }
    event.preventDefault()
    handleSendIntent()
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>): void {
    // Must preventDefault on dragover so the browser allows a drop.
    event.preventDefault()
    event.stopPropagation()
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current += 1
    setDragActive(true)
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) {
      setDragActive(false)
    }
  }

  function handleFileDrop(files: FileList | File[] | null): void {
    if (!files || files.length === 0) {
      return
    }
    if (!canAttach || !onUploadAttachment) {
      setDropError(t('attach.needProject'))
      return
    }
    setDropError(null)
    if (onClearUploadError) {
      onClearUploadError()
    }
    setUploading(true)
    void (async () => {
      try {
        for (const file of Array.from(files)) {
          await onUploadAttachment(file)
        }
      } finally {
        setUploading(false)
      }
    })()
  }

  /** Ctrl+V / Cmd+V: paste images and files from the clipboard into the chat. */
  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>): void {
    const items = event.clipboardData?.items
    if (!items) {
      return
    }
    const pasted: File[] = []
    for (const item of Array.from(items)) {
      if (item.kind !== 'file') {
        continue
      }
      const file = item.getAsFile()
      if (file) {
        pasted.push(file)
      }
    }
    if (pasted.length === 0) {
      return
    }
    event.preventDefault()
    handleFileDrop(pasted)
  }

  function handleDrop(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault()
    // Keep the drop inside the composer: ChatPage has a page-wide drop handler
    // for files dropped elsewhere, and bubbling caused the same file to be
    // uploaded twice (409 conflicts). Stop here so only one handler uploads.
    event.stopPropagation()
    dragDepthRef.current = 0
    setDragActive(false)
    handleFileDrop(event.dataTransfer.files)
  }

  return (
    <div
      className="relative bg-gradient-to-t from-app via-app/85 to-transparent"
      onDragOver={handleDragOver}
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <form
        className="mx-auto w-full max-w-3xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 sm:px-6"
        onSubmit={(event) => {
          event.preventDefault()
          handleSendIntent()
        }}
      >
        {micVisible && micError ? (
          <p
            role="status"
            className="mb-2 rounded-lg px-2 text-[11px] leading-4 text-content-muted"
          >
            {micError}
          </p>
        ) : null}
        {micNotice ? (
          <div
            role="status"
            className="animate-slide-up mb-2 flex items-center justify-between gap-2 rounded-xl border border-amber-400/40 bg-amber-500/25 px-3 py-2 text-xs leading-5 font-medium text-content shadow-lg backdrop-blur"
          >
            <span>{micNotice}</span>
            <button
              type="button"
              onClick={() => setMicNotice(null)}
              aria-label={t('common.close')}
              className="shrink-0 rounded-md p-0.5 text-content-muted hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <CloseIcon className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : null}
        {dropError ? (
          <p
            role="alert"
            className="mb-2 rounded-xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100"
          >
            {dropError}
          </p>
        ) : null}
        {attachUploadError ? (
          <p
            role="alert"
            className="mb-2 rounded-xl border border-red-500/25 bg-red-500/10 px-3 py-2 text-xs leading-5 text-red-200"
          >
            {attachUploadError}
          </p>
        ) : null}
        <div
          className={cn(
            'rounded-2xl border border-line bg-surface/95 p-1.5 shadow-[0_20px_60px_-24px_rgba(0,0,0,0.8)] backdrop-blur transition-colors focus-within:border-accent/40',
            dragActive && 'border-accent bg-accent/[0.06]',
          )}
          aria-busy={uploading}
        >
          <label htmlFor="composer" className="sr-only">
            {t('composer.label')}
          </label>
          <textarea
            id="composer"
            ref={textareaRef}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            enterKeyHint={prefersCoarsePointer() ? 'enter' : 'send'}
            rows={1}
            maxLength={MAX_MESSAGE_LENGTH}
            disabled={disabled}
            placeholder={placeholder}
            className="max-h-[200px] min-h-[44px] w-full resize-none bg-transparent px-3 py-2.5 text-[15px] leading-6 text-content placeholder:text-content-muted focus:outline-none disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-between gap-2 px-1 pb-0.5">
            <div className="flex min-w-0 items-center gap-1">
              {canAttach ? (
                <>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => attachInputRef.current?.click()}
                    disabled={!onUploadAttachment || streaming || disabled}
                    aria-label={t('attach.attachFile')}
                    title={t('attach.attachFile')}
                    className="h-8 w-8 shrink-0 rounded-lg"
                  >
                    <PaperclipIcon className="h-4 w-4" />
                  </Button>
                  <input
                    ref={attachInputRef}
                    type="file"
                    multiple
                    className="hidden"
                    aria-label={t('attach.attachFile')}
                    onChange={(event) => {
                      handleFileDrop(event.target.files)
                      event.target.value = ''
                    }}
                  />
                </>
              ) : null}
              {onOpenRoleChain ? (
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={onOpenRoleChain}
                  disabled={streaming || disabled}
                  aria-label={t('chat.chainTitle')}
                  title={t('chat.chainTitle')}
                  className="h-8 w-8 shrink-0 rounded-lg"
                >
                  <SparklesIcon className="h-4 w-4" />
                </Button>
              ) : null}
              {micVisible && onToggleMic ? (
                <span title={micLabel} className="inline-flex">
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => {
                      if (!micSupported) {
                        setMicNotice(micLabel)
                        return
                      }
                      onToggleMic()
                    }}
                    disabled={streaming || disabled}
                    aria-pressed={listening}
                    aria-label={micLabel}
                    className={cn(
                      'h-8 w-8 shrink-0 rounded-lg',
                      listening && 'bg-amber-400/10 text-amber-200',
                      !micSupported && 'opacity-60',
                    )}
                  >
                    <MicIcon className={cn('h-4 w-4', listening && 'animate-pulse')} />
                  </Button>
                </span>
              ) : null}
              <p className="hidden px-2 text-[11px] text-content-muted sm:block" aria-live="polite">
                {listening
                  ? t('flow.voice.listening')
                  : streaming
                    ? t('composer.typing')
                    : t('composer.hint')}
              </p>
              <p className="px-2 text-[11px] text-content-muted sm:hidden" aria-live="polite">
                {listening
                  ? t('flow.voice.listeningShort')
                  : streaming
                    ? t('composer.typingShort')
                    : ''}
              </p>
            </div>
            <div className="relative flex shrink-0 items-center gap-1.5">
              {queue.length > 0 ? (
                <span
                  aria-hidden="true"
                  className="pointer-events-none flex h-5 min-w-5 items-center justify-center rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-none text-ink-950"
                >
                  {queue.length}
                </span>
              ) : null}
              {streaming ? (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={onStop}
                  icon={<StopIcon className="h-3.5 w-3.5" />}
                  aria-label={t('composer.stopAria')}
                  className="rounded-xl"
                >
                  {t('composer.stop')}
                </Button>
              ) : (
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  disabled={sendDisabled}
                  aria-label={t('composer.sendAria')}
                  className="h-9 w-9 rounded-xl p-0"
                >
                  <SendIcon className="h-4 w-4" />
                </Button>
              )}
            </div>
          </div>
          {canAttach ? (
            <AttachChips
              attachments={attachments}
              detachingId={detachingId}
              onDetach={onDetach ?? (() => {})}
              onDownload={onDownloadAttachment}
              onRetry={onRetryAttachment}
              retryingId={retryingAttachmentId}
            />
          ) : null}
        </div>
      </form>
    </div>
  )
}
