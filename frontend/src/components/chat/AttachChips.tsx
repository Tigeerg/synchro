import { useTranslation } from 'react-i18next'
import type { AttachmentRead } from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { CloseIcon, DownloadIcon, PaperclipIcon } from '../ui/Icons'
import { cn } from '../../lib/cn'

interface AttachChipsProps {
  attachments: AttachmentRead[]
  detachingId: string | null
  onDetach: (attachmentId: string) => void
  onDownload?: (attachment: AttachmentRead) => void
  onRetry?: (attachmentId: string) => void
  retryingId?: string | null
}

export function AttachChips({
  attachments,
  detachingId,
  onDetach,
  onDownload,
  onRetry,
  retryingId = null,
}: AttachChipsProps): JSX.Element | null {
  const { t } = useTranslation()
  if (attachments.length === 0) {
    return null
  }
  return (
    <div className="mt-2">
      <ul className="flex flex-wrap gap-1.5" aria-label={t('attach.chipsLabel')}>
        {attachments.map((attachment) => {
          const pending = attachment.extract_status === 'pending'
          const unsupported = attachment.extract_status === 'none'
          const failed = attachment.extract_status === 'failed'
          const busy = detachingId === attachment.id
          const retrying = retryingId === attachment.id
          const label = t('attach.detachAria', { name: attachment.name })
          const retryLabel = t('attach.retryAria', { name: attachment.name })
          return (
            <li key={attachment.id} className="max-w-full">
              <span className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-accent/25 bg-accent/10 py-0.5 pl-2 pr-0.5 text-xs leading-4 text-content">
                <PaperclipIcon className="h-3 w-3 shrink-0 text-content-muted" />
                <span className="truncate" title={attachment.path} aria-label={attachment.name}>
                  {attachment.name}
                </span>
                <span className="shrink-0 text-[10px] text-content-muted">
                  {formatFileSize(attachment.size_bytes)}
                </span>
                <span
                  className={cn(
                    'shrink-0 rounded-md px-1.5 py-px text-[10px] font-medium',
                    pending
                      ? 'bg-amber-400/10 text-amber-200'
                      : attachment.extract_status === 'failed'
                        ? 'bg-red-500/10 text-red-200'
                        : 'bg-mint/15 text-mint-soft',
                  )}
                >
                  {pending
                    ? t('attach.status.pending')
                    : unsupported
                      ? t('attach.status.unsupported')
                      : attachment.extract_status === 'failed'
                        ? t('attach.status.failed')
                        : t('attach.status.ready')}
                </span>
                {onDownload ? (
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => onDownload(attachment)}
                    aria-label={t('attach.downloadAria', { name: attachment.name })}
                    title={t('attach.downloadAria', { name: attachment.name })}
                    className="h-5 w-5 shrink-0 rounded-md"
                  >
                    <DownloadIcon className="h-3 w-3" />
                  </Button>
                ) : null}
                {failed && onRetry ? (
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => onRetry(attachment.id)}
                    disabled={busy || retrying}
                    aria-label={retryLabel}
                    title={retryLabel}
                    className="h-5 shrink-0 rounded-md px-1.5 text-[10px] font-medium text-accent-soft"
                  >
                    {t('attach.retry')}
                  </Button>
                ) : null}
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => onDetach(attachment.id)}
                  disabled={busy}
                  aria-label={label}
                  title={label}
                  className="h-5 w-5 shrink-0 rounded-md"
                >
                  <CloseIcon className="h-3 w-3" />
                </Button>
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
