import { useTranslation } from 'react-i18next'
import type { AttachmentRead } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatFileSize } from '../../lib/workspaceFiles'
import { PaperclipIcon } from '../ui/Icons'

interface MessageAttachmentsProps {
  attachments: AttachmentRead[]
  className?: string
  /** When set, clicking a chip opens the file viewer. */
  onView?: (attachment: AttachmentRead) => void
}

/**
 * Compact read-only chips for the attachments bound to a sent message. This is
 * history: there is no detach action and no extraction status — just name/size.
 */
export function MessageAttachments({
  attachments,
  className,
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
      {attachments.map((attachment) => {
        const chip = (
          <span className="inline-flex max-w-full items-center gap-1 rounded-md border border-line bg-surface/70 px-1.5 py-0.5 text-[11px] leading-4 text-content-muted">
            <PaperclipIcon className="h-3 w-3 shrink-0 text-content-muted" />
            <span className="truncate">{attachment.name}</span>
            <span className="shrink-0 text-[10px] text-content-muted">
              {formatFileSize(attachment.size_bytes)}
            </span>
          </span>
        )
        return (
          <li key={attachment.id} className="max-w-full" title={attachment.path}>
            {onView ? (
              <button
                type="button"
                onClick={() => onView(attachment)}
                aria-label={t('attach.viewerOpen', { name: attachment.name })}
                className="max-w-full rounded-md text-left transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {chip}
              </button>
            ) : (
              chip
            )}
          </li>
        )
      })}
    </ul>
  )
}
