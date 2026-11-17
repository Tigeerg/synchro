import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { attachmentsApi } from '../../api/endpoints'
import type { AttachmentRead } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { PaperclipIcon, RefreshIcon } from '../ui/Icons'
import { VersionHistoryDialog } from './VersionHistoryDialog'

interface MessageAttachmentsProps {
  attachments: AttachmentRead[]
  className?: string
  /** Conversation the attachments belong to; required to fetch image bytes. */
  conversationId?: string
  /** When set, clicking a chip opens the file viewer. */
  onView?: (attachment: AttachmentRead) => void
  /** Called after a version is restored so the chat can reload attachments. */
  onRestored?: () => void
}

function isImage(attachment: AttachmentRead): boolean {
  return typeof attachment.mime === 'string' && attachment.mime.toLowerCase().startsWith('image/')
}

/** The compact read-only chip rendered for non-image attachments (and image fallback). */
function Chip({ attachment }: { attachment: AttachmentRead }): JSX.Element {
  return (
    <span className="inline-flex max-w-full items-center gap-1 rounded-md border border-line bg-surface/70 px-1.5 py-0.5 text-[11px] leading-4 text-content-muted">
      <PaperclipIcon className="h-3 w-3 shrink-0 text-content-muted" />
      <span className="truncate">{attachment.name}</span>
      <span className="shrink-0 text-[10px] text-content-muted">
        {formatFileSize(attachment.size_bytes)}
      </span>
    </span>
  )
}

/**
 * Lazily loads the bytes of an IMAGE attachment and renders it as a small
 * rounded thumbnail. While loading shows a compact placeholder; on error shows
 * an explicit message with a "Retry" button that re-downloads the bytes.
 * Clicking opens the existing file viewer (`onView`). The plain file chip is
 * only used for non-image attachments.
 */
function ImageThumbnail({
  attachment,
  conversationId,
  onView,
}: {
  attachment: AttachmentRead
  conversationId: string
  onView?: (attachment: AttachmentRead) => void
}): JSX.Element {
  const { t } = useTranslation()
  const [objectUrl, setObjectUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [imgBroken, setImgBroken] = useState(false)

  useEffect(() => {
    let cancelled = false
    let url: string | null = null
    const controller = new AbortController()
    attachmentsApi
      .download(conversationId, attachment.id, controller.signal)
      .then((blob) => {
        if (cancelled) {
          return
        }
        // The download endpoint serves octet-stream; re-wrap with the real mime
        // so browsers render SVG/PNG thumbnails instead of treating them as files.
        const typed =
          blob.type && blob.type !== 'application/octet-stream'
            ? blob
            : new Blob([blob], { type: attachment.mime || 'image/png' })
        url = URL.createObjectURL(typed)
        setObjectUrl(url)
      })
      .catch(() => {
        if (!cancelled) {
          setFailed(true)
        }
      })
    return () => {
      cancelled = true
      controller.abort()
      if (url) {
        URL.revokeObjectURL(url)
      }
    }
  }, [conversationId, attachment.id, attempt])

  const retry = useCallback((): void => {
    setFailed(false)
    setImgBroken(false)
    setObjectUrl(null)
    setAttempt((current) => current + 1)
  }, [])

  // Download failed: show an explicit error + retry instead of a silent chip.
  if (failed) {
    return (
      <span className="inline-flex max-w-sm flex-col gap-1 rounded-md border border-line bg-surface/70 px-2 py-1.5" role="alert">
        <span className="text-[11px] leading-4 text-content-muted">
          {t('attach.imageLoadFailed', { name: attachment.name })}
        </span>
        <span className="flex">
          <Button variant="secondary" size="sm" onClick={retry}>
            {t('common.retry')}
          </Button>
        </span>
      </span>
    )
  }

  // Still loading: compact placeholder so the layout does not jump.
  if (!objectUrl) {
    return (
      <span className="inline-flex max-w-[10rem] items-center gap-1 rounded-md border border-line bg-surface/70 px-1.5 py-0.5 text-[11px] leading-4 text-content-muted">
        <PaperclipIcon className="h-3 w-3 shrink-0 text-content-muted" />
        <span className="truncate">{attachment.name}</span>
      </span>
    )
  }

  // Image bytes loaded but the browser cannot render them (e.g. an unexpected
  // type): fall back to the plain file chip so the attachment never disappears.
  if (imgBroken) {
    return onView ? (
      <button
        type="button"
        onClick={() => onView(attachment)}
        aria-label={t('attach.viewerOpen', { name: attachment.name })}
        className="max-w-full rounded-md text-left transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <Chip attachment={attachment} />
      </button>
    ) : (
      <Chip attachment={attachment} />
    )
  }

  const img = (
    <img
      src={objectUrl}
      alt={attachment.name}
      title={attachment.name}
      onError={() => setImgBroken(true)}
      className="block h-auto max-h-40 w-auto max-w-full"
    />
  )

  if (!onView) {
    return (
      <span
        className="inline-block max-w-[10rem] overflow-hidden rounded-md border border-line"
        title={attachment.path}
      >
        {img}
      </span>
    )
  }

  return (
    <button
      type="button"
      onClick={() => onView(attachment)}
      aria-label={t('attach.viewerOpen', { name: attachment.name })}
      title={attachment.path}
      className="block max-w-[10rem] overflow-hidden rounded-md border border-line transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      {img}
    </button>
  )
}

/**
 * Compact read-only chips for the attachments bound to a sent message. This is
 * history: there is no detach action and no extraction status — just name/size.
 * IMAGE attachments render as a lazy-loading thumbnail instead of a chip.
 */
export function MessageAttachments({
  attachments,
  className,
  conversationId,
  onView,
  onRestored,
}: MessageAttachmentsProps): JSX.Element | null {
  const { t } = useTranslation()
  const [historyOpen, setHistoryOpen] = useState(false)
  if (attachments.length === 0) {
    return null
  }
  // Offer rollback history when there is a generated (non-image) file to restore.
  const hasGenerated = attachments.some((attachment) => !isImage(attachment))
  return (
    <>
      <ul
        className={cn('mt-1.5 flex flex-wrap gap-1.5', className)}
        aria-label={t('attach.messageAttachmentsLabel')}
      >
        {attachments.map((attachment) => (
          <li key={attachment.id} className="max-w-full" title={attachment.path}>
            {isImage(attachment) && conversationId ? (
              <ImageThumbnail
                attachment={attachment}
                conversationId={conversationId}
                onView={onView}
              />
            ) : onView ? (
              <button
                type="button"
                onClick={() => onView(attachment)}
                aria-label={t('attach.viewerOpen', { name: attachment.name })}
                className="max-w-full rounded-md text-left transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Chip attachment={attachment} />
              </button>
            ) : (
              <Chip attachment={attachment} />
            )}
          </li>
        ))}
        {conversationId && hasGenerated ? (
          <li>
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              title={t('chat.fileHistory')}
              aria-label={t('chat.fileHistory')}
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] text-content-muted transition-colors hover:border-accent/40 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <RefreshIcon className="h-3 w-3" />
              {t('chat.fileHistory')}
            </button>
          </li>
        ) : null}
      </ul>
      {conversationId ? (
        <VersionHistoryDialog
          open={historyOpen}
          conversationId={conversationId}
          onClose={() => setHistoryOpen(false)}
          onRestored={() => onRestored?.()}
        />
      ) : null}
    </>
  )
}
