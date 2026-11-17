import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { FileVersion } from '../../api/types'
import { attachmentsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

interface VersionHistoryDialogProps {
  open: boolean
  conversationId: string
  onClose: () => void
  /** Called after a version is restored so the chat can reload attachments. */
  onRestored: () => void
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/**
 * Checkpoint history of generated files in this chat. Regenerating a file keeps
 * the previous version; here the user can bring an earlier one back.
 */
export function VersionHistoryDialog({
  open,
  conversationId,
  onClose,
  onRestored,
}: VersionHistoryDialogProps): JSX.Element {
  const { t, i18n } = useTranslation()
  const [items, setItems] = useState<FileVersion[]>([])
  const [loading, setLoading] = useState(false)
  const [restoringId, setRestoringId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [restored, setRestored] = useState<string | null>(null)

  useEffect(() => {
    if (!open) {
      setItems([])
      setError(null)
      setRestored(null)
      return undefined
    }
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    attachmentsApi
      .versions(conversationId, controller.signal)
      .then((data) => setItems(data.items))
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(toUserMessage(caught))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [open, conversationId])

  async function restore(version: FileVersion): Promise<void> {
    setRestoringId(version.id)
    setError(null)
    try {
      const attachment = await attachmentsApi.restoreVersion(conversationId, version.id)
      setRestored(attachment.name)
      onRestored()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setRestoringId(null)
    }
  }

  const body = loading ? (
    <p className="py-6 text-center text-sm text-content-muted">{t('chat.historyLoading')}</p>
  ) : items.length === 0 ? (
    <p className="py-6 text-center text-sm text-content-muted">{t('chat.historyEmpty')}</p>
  ) : (
    <ul className="space-y-2">
      {items.map((version) => (
        <li
          key={version.id}
          className="flex items-center gap-3 rounded-xl border border-line bg-surface/50 px-3 py-2"
        >
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm text-content">{version.name}</p>
            <p className="text-[11px] text-content-muted">
              {new Date(version.created_at).toLocaleString(i18n.language)} ·{' '}
              {formatSize(version.size_bytes)}
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            disabled={restoringId === version.id}
            onClick={() => void restore(version)}
          >
            {restoringId === version.id ? t('chat.restoring') : t('chat.restoreVersion')}
          </Button>
        </li>
      ))}
    </ul>
  )

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('chat.fileHistory')}
      description={t('chat.fileHistoryHint')}
      size="md"
      footer={
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t('common.close')}
        </Button>
      }
    >
      <div className="space-y-3">
        {restored ? (
          <p className="rounded-lg border border-accent/30 bg-accent/[0.06] px-3 py-2 text-xs text-accent-soft">
            {t('chat.restoredVersion', { name: restored })}
          </p>
        ) : null}
        {error ? (
          <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-200">
            {error}
          </p>
        ) : null}
        {body}
      </div>
    </Modal>
  )
}
