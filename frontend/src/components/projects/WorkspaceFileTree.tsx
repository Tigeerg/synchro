import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import type { FileBusy } from '../../hooks/useWorkspaceFiles'
import { formatNumber } from '../../lib/format'
import type { FileFolderGroup } from '../../lib/workspaceFiles'
import { FolderIcon } from '../ui/Icons'
import { WorkspaceFileRow } from './WorkspaceFileRow'

interface WorkspaceFileTreeProps {
  root: WorkspaceFile[]
  folders: FileFolderGroup[]
  busy: FileBusy
  onDownload: (file: WorkspaceFile) => void
  /** Pass undefined to hide delete actions (e.g. read-only file panels). */
  onDelete?: (file: WorkspaceFile) => void
  onView: (file: WorkspaceFile) => void
  onRetry: (file: WorkspaceFile) => void
  onRefresh: (file: WorkspaceFile) => void
}

export function WorkspaceFileTree({
  root,
  folders,
  busy,
  onDownload,
  onDelete,
  onView,
  onRetry,
  onRefresh,
}: WorkspaceFileTreeProps): JSX.Element {
  const { t } = useTranslation()
  const anyBusy = busy !== null && busy.kind !== 'upload'

  function rowBusy(file: WorkspaceFile): 'download' | 'delete' | 'extract' | null {
    if (busy && busy.kind !== 'upload' && busy.id === file.id) {
      return busy.kind as 'download' | 'delete' | 'extract'
    }
    return null
  }

  return (
    <div className="space-y-4">
      {root.length > 0 ? (
        <ul className="space-y-1.5">
          {root.map((file) => (
            <WorkspaceFileRow
              key={file.id}
              file={file}
              busyFor={rowBusy(file)}
              anyBusy={anyBusy}
              onDownload={() => onDownload(file)}
              onDelete={onDelete ? () => onDelete(file) : undefined}
              onView={() => onView(file)}
              onRetry={() => onRetry(file)}
              onRefresh={() => onRefresh(file)}
            />
          ))}
        </ul>
      ) : null}

      {folders.map((folder) => (
        <div key={folder.name} aria-label={t('project.files.folderAria', { name: folder.name })}>
          <div className="mb-1.5 flex items-center gap-1.5 px-1 text-xs font-medium text-content-muted">
            <FolderIcon className="h-4 w-4 text-accent-soft" />
            <span className="truncate">{folder.name}</span>
            <span className="text-content-muted">{formatNumber(folder.files.length)}</span>
          </div>
          <ul className="space-y-1.5">
            {folder.files.map((file) => (
              <WorkspaceFileRow
                key={file.id}
                file={file}
                busyFor={rowBusy(file)}
                anyBusy={anyBusy}
                onDownload={() => onDownload(file)}
                onDelete={onDelete ? () => onDelete(file) : undefined}
                onView={() => onView(file)}
                onRetry={() => onRetry(file)}
                onRefresh={() => onRefresh(file)}
              />
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}