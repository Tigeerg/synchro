import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import { formatFileSize } from '../../lib/workspaceFiles'
import {
  ArrowDownIcon,
  EyeIcon,
  HistoryIcon,
  MoveIcon,
  PencilIcon,
  RefreshIcon,
  ReplaceIcon,
  TrashIcon,
} from '../ui/Icons'
import { FileTypeIcon } from '../ui/FileTypeIcon'

interface WorkspaceFileRowProps {
  file: WorkspaceFile
  busyFor:
    | 'download'
    | 'replace'
    | 'delete'
    | 'extract'
    | 'rename'
    | 'move'
    | 'folder'
    | null
  anyBusy: boolean
  /** Nesting level (0 = project root); exposed for tests and tooltips. */
  depth?: number
  onDownload: () => void
  /** Explicit replacement (keeps the previous version in history). */
  onReplace?: () => void
  /** Version history of this file. */
  onVersions?: () => void
  /** Pass undefined to hide the delete action (e.g. read-only file panels). */
  onDelete?: () => void
  /** Pass undefined to hide rename/move (e.g. read-only panels). */
  onRename?: () => void
  onMove?: () => void
  onView: () => void
  onRetry: () => void
  onRefresh: () => void
  /** Render a horizontal tree connector when the row sits inside a folder. */
  nested?: boolean
}

const ROW_ACTION =
  'flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-elevated/[0.1] hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40'

/**
 * Compact single-line file row (file-explorer style): type icon, name, size, and
 * hover-revealed actions. A failed/pending extraction shows a small status hint.
 */
export function WorkspaceFileRow({
  file,
  busyFor,
  anyBusy,
  depth = 0,
  onDownload,
  onReplace,
  onVersions,
  onDelete,
  onRename,
  onMove,
  onView,
  onRetry,
  onRefresh,
  nested = false,
}: WorkspaceFileRowProps): JSX.Element {
  const { t } = useTranslation()
  const busy = busyFor !== null || anyBusy

  return (
    <li
      data-depth={depth}
      className="group relative flex items-center gap-1.5 rounded-md px-2 py-1 transition-colors hover:bg-elevated/[0.06]"
      aria-label={t('project.files.fileAria', {
        name: file.name,
        size: formatFileSize(file.size_bytes),
      })}
    >
      {nested ? (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute -left-2 top-1/2 h-px w-2 bg-line"
        />
      ) : null}
      <FileTypeIcon name={file.name} />
      <button
        type="button"
        onClick={onView}
        title={file.path}
        className="min-w-0 flex-1 truncate text-left text-[13px] text-content transition-colors hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        {file.name}
      </button>

      {file.version !== undefined && file.version > 1 ? (
        <span
          className="shrink-0 rounded bg-accent/10 px-1 py-0.5 text-[10px] font-medium tabular-nums text-accent-soft"
          title={t('project.files.versionBadge', { version: file.version })}
        >
          {t('project.files.versionBadge', { version: file.version })}
        </span>
      ) : null}

      <span className="w-14 shrink-0 text-right text-[10px] tabular-nums text-content-muted">
        {formatFileSize(file.size_bytes)}
      </span>

      <div className="absolute right-1 top-1/2 flex -translate-y-1/2 items-center gap-0.5 rounded-md bg-surface px-0.5 opacity-0 shadow-sm transition-opacity focus-within:opacity-100 group-hover:opacity-100 max-sm:static max-sm:translate-y-0 max-sm:opacity-100 max-sm:shadow-none">
        <button
          type="button"
          onClick={onView}
          disabled={busy}
          aria-label={t('extract.viewAria', { name: file.name })}
          title={t('extract.view')}
          className={ROW_ACTION}
        >
          <EyeIcon className="h-3.5 w-3.5" />
        </button>
        {file.extract_status === 'failed' ? (
          <button
            type="button"
            onClick={onRetry}
            disabled={busy}
            aria-label={t('extract.retryAria', { name: file.name })}
            title={t('extract.retryTitle')}
            className={ROW_ACTION}
          >
            <RefreshIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {file.extract_status === 'pending' ? (
          <button
            type="button"
            onClick={onRefresh}
            disabled={busy}
            aria-label={t('extract.refreshAria', { name: file.name })}
            title={t('extract.refresh')}
            className={ROW_ACTION}
          >
            <RefreshIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDownload}
          disabled={busy}
          aria-label={t('project.files.downloadAria', { name: file.name })}
          title={t('project.files.download')}
          className={ROW_ACTION}
        >
          <ArrowDownIcon className="h-3.5 w-3.5" />
        </button>
        {onReplace ? (
          <button
            type="button"
            onClick={onReplace}
            disabled={busy}
            aria-label={t('project.files.replaceAria', { name: file.name })}
            title={t('project.files.replace')}
            className={ROW_ACTION}
          >
            <ReplaceIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {onVersions ? (
          <button
            type="button"
            onClick={onVersions}
            disabled={busy}
            aria-label={t('project.files.versionsAria', { name: file.name })}
            title={t('project.files.versions')}
            className={ROW_ACTION}
          >
            <HistoryIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {onRename ? (
          <button
            type="button"
            onClick={onRename}
            disabled={busy}
            aria-label={t('project.files.renameAria', { name: file.name })}
            title={t('project.files.rename')}
            className={ROW_ACTION}
          >
            <PencilIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {onMove ? (
          <button
            type="button"
            onClick={onMove}
            disabled={busy}
            aria-label={t('project.files.moveAria', { name: file.name })}
            title={t('project.files.move')}
            className={ROW_ACTION}
          >
            <MoveIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
        {onDelete ? (
          <button
            type="button"
            onClick={onDelete}
            disabled={busy}
            aria-label={t('project.files.deleteAria', { name: file.name })}
            title={t('project.files.delete')}
            className={ROW_ACTION}
          >
            <TrashIcon className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
    </li>
  )
}
