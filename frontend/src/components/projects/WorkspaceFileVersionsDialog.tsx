import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { triggerBlobDownload, workspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { WorkspaceFile, WorkspaceFileVersion } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { DownloadIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'

interface WorkspaceFileVersionsDialogProps {
  open: boolean
  projectId: string
  file: WorkspaceFile | null
  onClose: () => void
}

/**
 * Version history of one project file. Every version can be downloaded by its
 * own id; the current row carries a badge while older ones stay readable.
 */
export function WorkspaceFileVersionsDialog({
  open,
  projectId,
  file,
  onClose,
}: WorkspaceFileVersionsDialogProps): JSX.Element {
  const { t, i18n } = useTranslation()
  const [items, setItems] = useState<WorkspaceFileVersion[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [downloadingId, setDownloadingId] = useState<string | null>(null)
  const fileId = file?.id ?? ''

  useEffect(() => {
    if (!open || !fileId) {
      setItems([])
      setError(null)
      setLoading(false)
      setDownloadingId(null)
      return undefined
    }
    const controller = new AbortController()
    setItems([])
    setError(null)
    setLoading(true)
    workspaceApi
      .fileVersions(projectId, fileId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setItems(data.items)
        }
      })
      .catch((caught) => {
        if (!controller.signal.aborted) {
          setError(toUserMessage(caught) || t('project.files.versionsLoadError'))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [fileId, open, projectId, t])

  async function downloadVersion(version: WorkspaceFileVersion): Promise<void> {
    if (!file) {
      return
    }
    setDownloadingId(version.id)
    setError(null)
    try {
      const blob = await workspaceApi.download(projectId, version.id)
      triggerBlobDownload(blob, file.name)
    } catch (caught) {
      setError(toUserMessage(caught) || t('project.files.versionDownloadError'))
    } finally {
      setDownloadingId(null)
    }
  }

  let body: JSX.Element
  if (loading) {
    body = (
      <p className="py-6 text-center text-sm text-content-muted">
        {t('project.files.versionsLoading')}
      </p>
    )
  } else if (items.length === 0) {
    body = (
      <p className="py-6 text-center text-sm text-content-muted">
        {t('project.files.versionsEmpty')}
      </p>
    )
  } else {
    body = (
      <ul className="space-y-2" aria-label={t('project.files.versionsTitle')}>
        {items.map((version) => (
          <li
            key={version.id}
            className="flex items-center gap-3 rounded-xl border border-line bg-surface/50 px-3 py-2"
          >
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm text-content">
                <span className="font-medium tabular-nums">
                  {t('project.files.versionBadge', { version: version.version })}
                </span>
                {version.is_current ? (
                  <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent-soft">
                    {t('project.files.versionCurrent')}
                  </span>
                ) : null}
              </p>
              <p className="text-[11px] text-content-muted">
                {formatFileSize(version.size_bytes)} ·{' '}
                {formatDateTime(version.created_at, i18n.language)}
              </p>
            </div>
            <Button
              variant="ghost"
              size="sm"
              icon={<DownloadIcon className="h-4 w-4" />}
              loading={downloadingId === version.id}
              aria-label={t('project.files.versionDownloadAria', {
                version: version.version,
              })}
              onClick={() => void downloadVersion(version)}
            >
              {t('project.files.download')}
            </Button>
          </li>
        ))}
      </ul>
    )
  }

  return (
    <Modal
      open={open && file !== null}
      onClose={onClose}
      title={t('project.files.versionsTitle')}
      description={file ? t('project.files.versionsHint', { name: file.name }) : undefined}
      size="md"
      footer={
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t('common.close')}
        </Button>
      }
    >
      <div className="space-y-3">
        {error ? (
          <p
            role="alert"
            className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-200"
          >
            {error}
          </p>
        ) : null}
        {body}
      </div>
    </Modal>
  )
}
