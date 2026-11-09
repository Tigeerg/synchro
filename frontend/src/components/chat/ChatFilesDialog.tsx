import { useTranslation } from 'react-i18next'
import type { AttachmentRead } from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { Modal } from '../ui/Modal'

interface ChatFilesDialogProps {
  open: boolean
  attachments: AttachmentRead[]
  onClose: () => void
  onView: (attachment: AttachmentRead) => void
  onDownload: (attachment: AttachmentRead) => void
}

/** All files ever attached to this chat, with view/download actions. */
export function ChatFilesDialog({
  open,
  attachments,
  onClose,
  onView,
  onDownload,
}: ChatFilesDialogProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('chat.filesTitle')}
      description={t('chat.filesDescription')}
      size="lg"
    >
      {attachments.length === 0 ? (
        <EmptyState compact title={t('chat.filesEmpty')} />
      ) : (
        <ul className="max-h-[60vh] space-y-1 overflow-y-auto" aria-label={t('chat.filesTitle')}>
          {attachments.map((attachment) => (
            <li
              key={attachment.id}
              className="flex items-center gap-2 rounded-xl border border-line bg-surface-muted/50 px-3 py-2"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-content">{attachment.name}</span>
                <span className="block truncate text-[11px] text-content-muted">
                  {attachment.path} · {formatFileSize(attachment.size_bytes)}
                </span>
              </span>
              <Button variant="ghost" size="sm" onClick={() => onView(attachment)}>
                {t('chat.filesView')}
              </Button>
              <Button variant="ghost" size="sm" onClick={() => onDownload(attachment)}>
                {t('attach.viewerDownload')}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 flex justify-end">
        <Button variant="secondary" size="sm" onClick={onClose}>
          {t('common.close')}
        </Button>
      </div>
    </Modal>
  )
}