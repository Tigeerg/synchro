import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { attachmentsApi } from '../../api/endpoints'
import type { AttachmentRead } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatFileSize } from '../../lib/workspaceFiles'
import { PaperclipIcon } from '../ui/Icons'

interface MessageAttachmentsProps {
  attachments: AttachmentRead[]
  className?: string
  /** Conversation the attachments belong to; required to fetch image bytes. */
  conversationId?: string
  /** When set, clicking a chip opens the file viewer. */
  onView?: (attachment: AttachmentRead) => void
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
 * rounded thumbnail. Falls back to the file chip quietly while loading or on
 * error. Clicking opens the existing file viewer (`onView`).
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
        url = URL.createObjectURL(blob)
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
  }, [conversationId, attachment.id])

  // Loading or error: quietly fall back to the plain chip.
  if (!objectUrl || failed) {
    return <Chip attachment={attachment} />
  }

  const img = (
    <img
      src={objectUrl}
      alt={attachment.name}
      title={attachment.name}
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
}: MessageAttachmentsProps): JSX.Element | null {
  const { t } = useTranslation()
  if (attachments.length === 0) {
    return null
  }
  return (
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
    </ul>
  )
}
