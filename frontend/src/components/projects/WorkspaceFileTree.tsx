import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import type { FileBusy } from '../../hooks/useWorkspaceFiles'
import { formatNumber } from '../../lib/format'
import type { FileFolderGroup } from '../../lib/workspaceFiles'
import { ChevronDownIcon, FolderIcon } from '../ui/Icons'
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
  /** Root folder label (e.g. the project name) shown as the top tree node. */
  rootLabel?: string
}

/**
 * Collapsible folder tree (file-manager style): root files first, then each
 * folder as an expandable node with indented children. Folders start expanded.
 * An optional `rootLabel` renders a highlighted root folder (the project) as
 * the top node.
 */
export function WorkspaceFileTree({
  root,
  folders,
  busy,
  onDownload,
  onDelete,
  onView,
  onRetry,
  onRefresh,
  rootLabel,
}: WorkspaceFileTreeProps): JSX.Element {
  const { t } = useTranslation()
  const anyBusy = busy !== null && busy.kind !== 'upload'
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  function rowBusy(file: WorkspaceFile): 'download' | 'delete' | 'extract' | null {
    if (busy && busy.kind !== 'upload' && busy.id === file.id) {
      return busy.kind as 'download' | 'delete' | 'extract'
    }
    return null
  }

  return (
    <div className="space-y-0.5">
      {rootLabel ? (
        <div className="flex items-center gap-1.5 rounded-lg bg-elevated/5 px-2 py-1.5">
          <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
          <span className="min-w-0 flex-1 truncate text-xs font-semibold text-content">
            {rootLabel}
          </span>
          <span className="shrink-0 w-14 text-right text-[11px] text-content-muted">
            {formatNumber(root.length + folders.reduce((sum, f) => sum + f.files.length, 0))}
          </span>
        </div>
      ) : null}
      {root.length > 0 ? (
        <ul className="space-y-0.5">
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

      {folders.map((folder) => {
        const isCollapsed = collapsed[folder.name] ?? false
        return (
          <div key={folder.name}>
            <button
              type="button"
              onClick={() =>
                setCollapsed((current) => ({ ...current, [folder.name]: !isCollapsed }))
              }
              aria-expanded={!isCollapsed}
              aria-label={t('project.files.folderAria', { name: folder.name })}
              className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <ChevronDownIcon
                className={`h-3.5 w-3.5 shrink-0 transition-transform ${isCollapsed ? '-rotate-90' : ''}`}
              />
              <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
              <span className="min-w-0 flex-1 truncate">{folder.name}</span>
              <span className="shrink-0 w-14 text-right text-content-muted">
                {formatNumber(folder.files.length)}
              </span>
            </button>
            {!isCollapsed ? (
              <ul className="ml-3 space-y-0.5 border-l border-line pl-1.5">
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
                    nested
                  />
                ))}
              </ul>
            ) : null}
          </div>
        )
      })}
    </div>
  )
}
