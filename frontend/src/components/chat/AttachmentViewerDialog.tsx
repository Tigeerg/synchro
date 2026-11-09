import { useTranslation } from 'react-i18next'
import type { AttachmentRead, ExtractedText } from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

interface AttachmentViewerDialogProps {
  open: boolean
  attachment: AttachmentRead
  text: ExtractedText | null
  loading: boolean
  error: string | null
  onClose: () => void
  onDownload: () => void
}

export function AttachmentViewerDialog({
  open,
  attachment,
  text,
  loading,
  error,
  onClose,
  onDownload,
}: AttachmentViewerDialogProps): JSX.Element {
  const { t } = useTranslation()
  const hasText = Boolean(text?.text)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={attachment.name}
      description={`${attachment.path} · ${formatFileSize(attachment.size_bytes)}`}
      size="lg"
      footer={
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[11px] text-content-muted" title={attachment.path}>
            {attachment.path}
          </span>
          <div className="flex shrink-0 items-center gap-2">
            <Button variant="ghost" size="sm" onClick={onDownload}>
              {t('attach.viewerDownload')}
            </Button>
            <Button variant="secondary" size="sm" onClick={onClose}>
              {t('common.close')}
            </Button>
          </div>
        </div>
      }
    >
      {loading ? (
        <p className="text-sm text-content-muted">{t('attach.viewerLoading')}</p>
      ) : error ? (
        <p role="alert" className="text-sm text-red-300">
          {error}
        </p>
      ) : hasText && text ? (
        <div className="space-y-2">
          <p className="rounded-lg border border-line bg-elevated/[0.06] px-3 py-2 text-[11px] leading-4 text-content-muted">
            {t('attach.viewerAnonymizedNote')}
          </p>
          {text.redactions > 0 ? (
            <p className="text-[11px] text-amber-200/90">
              {t('attach.viewerRedactions', { count: text.redactions })}
            </p>
          ) : null}
          <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-app/60 p-3 text-[12px] leading-5 text-content">
            {text.text}
          </pre>
        </div>
      ) : (
        <p className="text-sm text-content-muted">{t('attach.viewerUnavailable')}</p>
      )}
    </Modal>
  )
}
