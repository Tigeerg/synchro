import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import { formatRelativeDate } from '../../lib/format'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { ArrowDownIcon, EyeIcon, RefreshIcon, TrashIcon } from '../ui/Icons'
import { FileTypeIcon } from '../ui/FileTypeIcon'
import { ExtractStatusBadge } from './ExtractStatusBadge'

interface WorkspaceFileRowProps {
  file: WorkspaceFile
  busyFor: 'download' | 'delete' | 'extract' | null
  anyBusy: boolean
  onDownload: () => void
  /** Pass undefined to hide the delete action (e.g. read-only file panels). */
  onDelete?: () => void
  onView: () => void
  onRetry: () => void
  onRefresh: () => void
}

export function WorkspaceFileRow({
  file,
  busyFor,
  anyBusy,
  onDownload,
  onDelete,
  onView,
  onRetry,
  onRefresh,
}: WorkspaceFileRowProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <li
      className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-elevated/[0.06]"
      aria-label={t('project.files.fileAria', {
        name: file.name,
        size: formatFileSize(file.size_bytes),
      })}
    >
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <FileTypeIcon name={file.name} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm text-content" title={file.path}>
            {file.name}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-content-muted">
            <span>
              {formatFileSize(file.size_bytes)} · {formatRelativeDate(file.created_at)}
            </span>
            <ExtractStatusBadge status={file.extract_status} />
          </p>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {file.extract_status === 'ready' ? (
          <Button
            variant="secondary"
            size="sm"
            disabled={busyFor !== null || anyBusy}
            onClick={onView}
            aria-label={t('extract.viewAria', { name: file.name })}
            title={t('extract.view')}
            icon={<EyeIcon className="h-4 w-4" />}
          >
            {t('extract.view')}
          </Button>
        ) : null}
        {file.extract_status === 'failed' ? (
          <Button
            variant="secondary"
            size="sm"
            loading={busyFor === 'extract'}
            disabled={busyFor !== null || anyBusy}
            onClick={onRetry}
            aria-label={t('extract.retryAria', { name: file.name })}
            title={t('extract.retryTitle')}
            icon={<RefreshIcon className="h-4 w-4" />}
          >
            {t('extract.retry')}
          </Button>
        ) : null}
        {file.extract_status === 'pending' ? (
          <Button
            variant="ghost"
            size="sm"
            disabled={busyFor !== null || anyBusy}
            onClick={onRefresh}
            aria-label={t('extract.refreshAria', { name: file.name })}
            title={t('extract.refresh')}
            icon={<RefreshIcon className="h-4 w-4" />}
          >
            {t('extract.refresh')}
          </Button>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          loading={busyFor === 'download'}
          disabled={busyFor !== null || anyBusy}
          onClick={onDownload}
          aria-label={t('project.files.downloadAria', { name: file.name })}
          title={t('project.files.download')}
          icon={<ArrowDownIcon className="h-4 w-4" />}
        />
        {onDelete ? (
          <Button
            variant="ghost"
            size="sm"
            loading={busyFor === 'delete'}
            disabled={busyFor !== null || anyBusy}
            onClick={onDelete}
            aria-label={t('project.files.deleteAria', { name: file.name })}
            title={t('project.files.delete')}
            icon={<TrashIcon className="h-4 w-4" />}
          />
        ) : null}
      </div>
    </li>
  )
}