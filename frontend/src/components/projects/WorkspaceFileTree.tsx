import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import type { FileBusy } from '../../hooks/useWorkspaceFiles'
import { formatNumber } from '../../lib/format'
import { childFolders, filesInFolder, folderBaseName, parentFolder } from '../../lib/workspaceFiles'
import { ChevronDownIcon, FolderIcon, MoveIcon, PencilIcon, PlusIcon, TrashIcon } from '../ui/Icons'
import { WorkspaceFileRow } from './WorkspaceFileRow'

interface WorkspaceFileTreeProps {
  /** Files to show (already filtered if a search is active). */
  files: WorkspaceFile[]
  /** Every folder path to render, including empty ones. */
  folders: string[]
  busy: FileBusy
  onDownload: (file: WorkspaceFile) => void
  onReplace?: (file: WorkspaceFile) => void
  onVersions?: (file: WorkspaceFile) => void
  /** Pass undefined to hide file actions (e.g. read-only file panels). */
  onDelete?: (file: WorkspaceFile) => void
  onRename?: (file: WorkspaceFile) => void
  onMove?: (file: WorkspaceFile) => void
  onView: (file: WorkspaceFile) => void
  onRetry: (file: WorkspaceFile) => void
  onRefresh: (file: WorkspaceFile) => void
  /** Folder actions; omitted in read-only panels. */
  onRenameFolder?: (folder: string) => void
  onMoveFolder?: (folder: string) => void
  onDeleteFolder?: (folder: string) => void
  onUploadToFolder?: (folder: string) => void
  /** localStorage key for collapsed folders; state survives a page reload. */
  persistKey?: string
  /** Root folder label (e.g. the project name) shown as the top tree node. */
  rootLabel?: string
}

const COLLAPSE_PREFIX = 'synchro.files.collapsed:'

function readCollapsed(key: string | undefined): Record<string, boolean> {
  if (!key || typeof window === 'undefined') {
    return {}
  }
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(COLLAPSE_PREFIX + key) ?? 'null')
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {}
    }
    const out: Record<string, boolean> = {}
    for (const [folder, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (value === true) {
        out[folder] = true
      }
    }
    return out
  } catch {
    return {}
  }
}

function writeCollapsed(key: string | undefined, value: Record<string, boolean>): void {
  if (!key || typeof window === 'undefined') {
    return
  }
  try {
    window.localStorage.setItem(COLLAPSE_PREFIX + key, JSON.stringify(value))
  } catch {
    // Storage may be full or disabled (private mode); the tree still works.
  }
}

const FOLDER_ACTION =
  'flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-content-muted transition-colors hover:bg-elevated/[0.1] hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-40'

function rowBusyKind(
  busy: FileBusy,
  id: string,
): 'download' | 'replace' | 'delete' | 'extract' | 'rename' | 'move' | 'folder' | null {
  if (busy && busy.kind !== 'upload' && 'id' in busy && busy.id === id) {
    return busy.kind
  }
  return null
}

/**
 * Collapsible file tree for a project workspace: nested folders (any depth),
 * files with inline actions and optional folder actions. One storage — the
 * same rows the chat files panel reads.
 */
export function WorkspaceFileTree({
  files,
  folders,
  busy,
  onDownload,
  onReplace,
  onVersions,
  onDelete,
  onRename,
  onMove,
  onView,
  onRetry,
  onRefresh,
  onRenameFolder,
  onMoveFolder,
  onDeleteFolder,
  onUploadToFolder,
  persistKey,
  rootLabel,
}: WorkspaceFileTreeProps): JSX.Element {
  const { t } = useTranslation()
  const anyBusy = busy !== null && busy.kind !== 'upload'
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(() =>
    readCollapsed(persistKey),
  )

  // Switching project/panel (or reopening the page) restores that key's state.
  useEffect(() => {
    setCollapsed(readCollapsed(persistKey))
  }, [persistKey])

  function toggle(path: string): void {
    setCollapsed((current) => {
      const next = { ...current, [path]: !current[path] }
      if (!next[path]) {
        delete next[path]
      }
      writeCollapsed(persistKey, next)
      return next
    })
  }

  function renderFiles(list: WorkspaceFile[]): JSX.Element {
    return (
      <ul className="space-y-0.5">
        {list.map((file) => {
          const depth = parentFolder(file.path).split('/').filter(Boolean).length
          return (
            <WorkspaceFileRow
              key={file.id}
              file={file}
              depth={depth}
              busyFor={rowBusyKind(busy, file.id)}
              anyBusy={anyBusy}
              onDownload={() => onDownload(file)}
              onReplace={onReplace ? () => onReplace(file) : undefined}
              onVersions={onVersions ? () => onVersions(file) : undefined}
              onDelete={onDelete ? () => onDelete(file) : undefined}
              onRename={onRename ? () => onRename(file) : undefined}
              onMove={onMove ? () => onMove(file) : undefined}
              onView={() => onView(file)}
              onRetry={() => onRetry(file)}
              onRefresh={() => onRefresh(file)}
              nested={depth > 0}
            />
          )
        })}
      </ul>
    )
  }

  function renderFolder(path: string, depth: number): JSX.Element {
    const isCollapsed = collapsed[path] ?? false
    const ownFiles = filesInFolder(files, path)
    const children = childFolders(folders, path)
    const total = files.filter((file) => file.path.startsWith(`${path}/`)).length
    const hasActions = Boolean(
      onRenameFolder || onMoveFolder || onDeleteFolder || onUploadToFolder,
    )
    return (
      <div key={path}>
        <div
          data-depth={depth}
          className="group/folder flex items-center gap-1 rounded-lg pr-1 transition-colors hover:bg-elevated/[0.06]"
        >
          <button
            type="button"
            onClick={() => toggle(path)}
            aria-expanded={!isCollapsed}
            aria-label={t('project.files.folderAria', { name: path, count: total })}
            className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-1 py-1 text-left text-[13px] font-medium text-content-muted transition-colors hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <ChevronDownIcon
              className={`h-3.5 w-3.5 shrink-0 transition-transform ${isCollapsed ? '-rotate-90' : ''}`}
            />
            <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
            <span className="min-w-0 flex-1 truncate">{folderBaseName(path)}</span>
            <span className="shrink-0 text-[11px] text-content-muted">{formatNumber(total)}</span>
          </button>
          {hasActions ? (
            <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover/folder:opacity-100 max-sm:opacity-100">
              {onUploadToFolder ? (
                <button
                  type="button"
                  onClick={() => onUploadToFolder(path)}
                  disabled={anyBusy}
                  aria-label={t('project.files.uploadToFolder', { name: path })}
                  title={t('project.files.uploadToFolderTitle')}
                  className={FOLDER_ACTION}
                >
                  <PlusIcon className="h-3.5 w-3.5" />
                </button>
              ) : null}
              {onRenameFolder ? (
                <button
                  type="button"
                  onClick={() => onRenameFolder(path)}
                  disabled={anyBusy}
                  aria-label={t('project.files.renameFolderAria', { name: path })}
                  title={t('project.files.rename')}
                  className={FOLDER_ACTION}
                >
                  <PencilIcon className="h-3.5 w-3.5" />
                </button>
              ) : null}
              {onMoveFolder ? (
                <button
                  type="button"
                  onClick={() => onMoveFolder(path)}
                  disabled={anyBusy}
                  aria-label={t('project.files.moveFolderAria', { name: path })}
                  title={t('project.files.move')}
                  className={FOLDER_ACTION}
                >
                  <MoveIcon className="h-3.5 w-3.5" />
                </button>
              ) : null}
              {onDeleteFolder ? (
                <button
                  type="button"
                  onClick={() => onDeleteFolder(path)}
                  disabled={anyBusy}
                  aria-label={t('project.files.deleteFolderAria', { name: path })}
                  title={t('project.files.delete')}
                  className={`${FOLDER_ACTION} hover:text-rose-400`}
                >
                  <TrashIcon className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
        {!isCollapsed ? (
          // Each level adds its own indentation and a guide line, so nesting is
          // visible at any depth (files never sit flush with their parent).
          <div className="ml-2 space-y-0.5 border-l border-line/70 pl-2 sm:ml-3">
            {ownFiles.length > 0 ? renderFiles(ownFiles) : null}
            {children.map((child) => renderFolder(child, depth + 1))}
          </div>
        ) : null}
      </div>
    )
  }

  const rootFiles = filesInFolder(files, '')
  const topFolders = childFolders(folders, '')

  return (
    <div className="space-y-0.5">
      {rootLabel ? (
        <div className="flex items-center gap-1.5 rounded-lg bg-elevated/5 px-2 py-1.5">
          <FolderIcon className="h-4 w-4 shrink-0 text-accent-soft" />
          <span className="min-w-0 flex-1 truncate text-xs font-semibold text-content">
            {rootLabel}
          </span>
          <span className="w-14 shrink-0 text-right text-[11px] text-content-muted">
            {formatNumber(files.length)}
          </span>
        </div>
      ) : null}
      {rootFiles.length > 0 ? renderFiles(rootFiles) : null}
      {topFolders.map((folder) => renderFolder(folder, 0))}
    </div>
  )
}
