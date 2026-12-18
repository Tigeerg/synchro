import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import { useWorkspaceFileActions } from '../../hooks/useWorkspaceFileActions'
import { useWorkspaceFiles } from '../../hooks/useWorkspaceFiles'
import { formatNumber } from '../../lib/format'
import {
  collectFolderPaths,
  filesUnderFolder,
  filterWorkspaceFiles,
  folderBaseName,
  formatFileSize,
  parentFolder,
} from '../../lib/workspaceFiles'
import { triggerBlobDownload } from '../../api/endpoints'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, CloseIcon, FolderPlusIcon, PlusIcon, RefreshIcon, SearchIcon } from '../ui/Icons'
import { PromptDialog } from '../ui/PromptDialog'
import { Spinner } from '../ui/Spinner'
import { MoveEntryDialog } from './MoveEntryDialog'
import { WorkspaceFilePreviewer } from './WorkspaceFilePreviewer'
import { WorkspaceFileTree } from './WorkspaceFileTree'
import { WorkspaceFileVersionActions } from './WorkspaceFileVersionActions'

type DeleteTarget =
  | { kind: 'file'; file: WorkspaceFile }
  | { kind: 'folder'; folder: string; files: number; bytes: number }

type PromptTarget =
  | { kind: 'create-folder' }
  | { kind: 'rename-file'; file: WorkspaceFile }
  | { kind: 'rename-folder'; folder: string }
  | null

type MoveTarget =
  | { kind: 'file'; file: WorkspaceFile }
  | { kind: 'folder'; folder: string }
  | null

/**
 * Full-width file manager for the project page: tree, search, upload into a
 * folder, create/rename/move/delete for files and folders. Uses the project
 * workspace API (one storage shared with the chat files panel).
 */
export function ProjectFilesManager({
  projectId,
  projectName,
}: {
  projectId: string
  projectName: string
}): JSX.Element {
  const { t } = useTranslation()
  const state = useWorkspaceFiles(projectId)
  const { files, folders, total, usedBytes, limits, loading, error, busy, actionError } = state
  const versionActions = useWorkspaceFileActions(state)

  const [search, setSearch] = useState('')
  const [uploadFolder, setUploadFolder] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null)
  const [promptTarget, setPromptTarget] = useState<PromptTarget>(null)
  const [moveTarget, setMoveTarget] = useState<MoveTarget>(null)
  const [dialogError, setDialogError] = useState<string | null>(null)
  const [viewTarget, setViewTarget] = useState<WorkspaceFile | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // A deleted/renamed folder must not stay selected as the upload destination.
  useEffect(() => {
    if (uploadFolder && !folders.includes(uploadFolder)) {
      setUploadFolder('')
    }
  }, [folders, uploadFolder])

  const filtered = useMemo(() => filterWorkspaceFiles(files, search), [files, search])
  const visibleFolders = useMemo(
    () => (search.trim() ? collectFolderPaths(filtered) : folders),
    [filtered, folders, search],
  )

  async function handleDownload(file: WorkspaceFile): Promise<void> {
    try {
      const blob = await state.download(file)
      triggerBlobDownload(blob, file.name)
    } catch {
      // actionError is set by the hook; the alert below surfaces it.
    }
  }

  async function handleUpload(filesToUpload: FileList | null): Promise<void> {
    if (!filesToUpload || filesToUpload.length === 0) {
      return
    }
    versionActions.dismissNotice()
    const known = new Map(state.files.map((item) => [item.id, item]))
    for (const file of Array.from(filesToUpload)) {
      const outcome = await state.upload(file, uploadFolder)
      if (!outcome.ok) {
        break
      }
      const uploaded = outcome.file
      if (uploaded) {
        const previous = known.get(uploaded.id)
        if (uploaded.name !== file.name) {
          versionActions.showNotice(
            t('project.files.uploadRenamed', { name: uploaded.name }),
          )
        } else if (previous && (previous.version ?? 1) === (uploaded.version ?? 1)) {
          versionActions.showNotice(t('project.files.uploadDuplicate'))
        }
        known.set(uploaded.id, uploaded)
      }
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    if (deleteTarget.kind === 'file') {
      const ok = await state.remove(deleteTarget.file)
      if (ok) {
        setDeleteTarget(null)
      }
      return
    }
    const ok = await state.removeFolder(deleteTarget.folder)
    if (ok) {
      setDeleteTarget(null)
    }
  }

  async function handlePrompt(value: string): Promise<void> {
    if (!promptTarget) {
      return
    }
    let ok = false
    if (promptTarget.kind === 'create-folder') {
      ok = await state.createFolder(value)
    } else if (promptTarget.kind === 'rename-file') {
      ok = await state.renameFile(promptTarget.file, value)
    } else {
      const parent = parentFolder(promptTarget.folder)
      ok = await state.renameFolder(
        promptTarget.folder,
        parent ? `${parent}/${value}` : value,
      )
    }
    if (ok) {
      setPromptTarget(null)
    } else {
      // Keep the dialog open and show the reason inside it (BUG-035).
      setDialogError(state.lastWriteError() ?? t('project.files.actionFailed'))
    }
  }

  async function handleMove(destination: string): Promise<void> {
    if (!moveTarget) {
      return
    }
    const ok =
      moveTarget.kind === 'file'
        ? await state.moveFile(moveTarget.file, destination)
        : await state.renameFolder(
            moveTarget.folder,
            destination
              ? `${destination}/${folderBaseName(moveTarget.folder)}`
              : folderBaseName(moveTarget.folder),
          )
    if (ok) {
      setMoveTarget(null)
    } else {
      setDialogError(state.lastWriteError() ?? t('project.files.actionFailed'))
    }
  }

  function openPrompt(target: PromptTarget): void {
    setDialogError(null)
    setPromptTarget(target)
  }

  function openMove(target: MoveTarget): void {
    setDialogError(null)
    setMoveTarget(target)
  }

  function askDeleteFolder(folder: string): void {
    const inside = filesUnderFolder(files, folder)
    setDeleteTarget({
      kind: 'folder',
      folder,
      files: inside.length,
      bytes: inside.reduce((sum, file) => sum + file.size_bytes, 0),
    })
  }

  const promptConfig =
    promptTarget?.kind === 'create-folder'
      ? {
          title: t('project.files.newFolder'),
          label: t('project.files.newFolderLabel'),
          initialValue: uploadFolder ? `${uploadFolder}/` : '',
          confirmLabel: t('project.files.createFolderConfirm'),
        }
      : promptTarget?.kind === 'rename-file'
        ? {
            title: t('project.files.renameTitle'),
            label: t('project.files.renameFileLabel'),
            initialValue: promptTarget.file.name,
            confirmLabel: t('project.files.renameConfirm'),
          }
        : promptTarget?.kind === 'rename-folder'
          ? {
              title: t('project.files.renameTitle'),
              label: t('project.files.renameFolderLabel'),
              initialValue: folderBaseName(promptTarget.folder),
              confirmLabel: t('project.files.renameConfirm'),
            }
          : null

  const moveConfig =
    moveTarget?.kind === 'file'
      ? {
          title: t('project.files.moveFileTitle'),
          description: t('project.files.moveDescription', { name: moveTarget.file.name }),
          initialFolder: parentFolder(moveTarget.file.path),
          excludePrefix: null as string | null,
        }
      : moveTarget?.kind === 'folder'
        ? {
            title: t('project.files.moveFolderTitle'),
            description: t('project.files.moveDescription', {
              name: moveTarget.folder,
            }),
            initialFolder: parentFolder(moveTarget.folder),
            excludePrefix: moveTarget.folder,
          }
        : null

  return (
    <section aria-labelledby="project-files-title" className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <h2 id="project-files-title" className="text-sm font-semibold text-content">
            {t('project.files.title')}
          </h2>
          <span className="text-[11px] text-content-muted">
            {t('project.files.count', {
              count: total,
              formattedCount: formatNumber(total),
            })}
            {limits
              ? ` · ${t('project.files.storageUsed', {
                  used: formatFileSize(usedBytes),
                  total: formatFileSize(limits.max_project_bytes),
                })}`
              : ''}
          </span>
        </div>
        <Button
          variant="ghost"
          size="sm"
          icon={<RefreshIcon className="h-4 w-4" />}
          onClick={() => void state.reload()}
        >
          {t('common.retry')}
        </Button>
      </div>

      <div className="mt-3 flex flex-col gap-2 lg:flex-row lg:items-end">
        <label className="relative min-w-0 flex-1">
          <span className="sr-only">{t('project.files.searchAria')}</span>
          <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-content-muted" />
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={t('project.files.searchPlaceholder')}
            className="h-9 w-full rounded-xl border border-line bg-surface/80 pl-8 pr-8 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
          />
          {search ? (
            <button
              type="button"
              onClick={() => setSearch('')}
              aria-label={t('project.files.searchClear')}
              className="absolute right-1.5 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md text-content-muted hover:text-content"
            >
              <CloseIcon className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </label>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-[11px] text-content-muted">
            <span className="shrink-0">{t('project.files.uploadDestination')}</span>
            <select
              value={uploadFolder}
              onChange={(event) => setUploadFolder(event.target.value)}
              disabled={busy !== null}
              aria-label={t('project.files.uploadDestination')}
              className="h-9 max-w-[220px] rounded-xl border border-line bg-surface/80 px-2 text-xs text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            >
              <option value="">{t('project.files.moveRoot')}</option>
              {folders.map((path) => (
                <option key={path} value={path}>
                  {path}
                </option>
              ))}
            </select>
          </label>

          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="sr-only"
            aria-label={t('project.files.selectAria')}
            onChange={(event) => void handleUpload(event.target.files)}
          />
          <Button
            variant="secondary"
            size="sm"
            icon={<PlusIcon className="h-4 w-4" />}
            loading={busy?.kind === 'upload'}
            disabled={busy !== null}
            onClick={() => fileInputRef.current?.click()}
          >
            {busy?.kind === 'upload'
              ? t('project.files.uploading')
              : t('project.files.upload')}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            icon={<FolderPlusIcon className="h-4 w-4" />}
            disabled={busy !== null}
            onClick={() => openPrompt({ kind: 'create-folder' })}
          >
            {t('project.files.newFolder')}
          </Button>
        </div>
      </div>

      {actionError ? (
        <p
          role="alert"
          className="mt-2 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{actionError}</span>
          <button
            type="button"
            onClick={state.clearActionError}
            aria-label={t('common.close')}
            className="shrink-0 text-red-200/70 hover:text-red-100"
          >
            <CloseIcon className="h-3.5 w-3.5" />
          </button>
        </p>
      ) : null}

      <WorkspaceFileVersionActions
        projectId={projectId}
        state={state}
        actions={versionActions}
      />

      <div className="mt-3 flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-line bg-surface/30">
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-2">
          {loading && files.length === 0 && folders.length === 0 ? (
          <div className="flex justify-center py-10">
            <Spinner size="sm" label={t('project.files.loading')} />
          </div>
        ) : error && files.length === 0 ? (
          <EmptyState
            compact
            icon={<AlertIcon />}
            title={t('project.files.loadErrorTitle')}
            description={error}
            action={
              <Button variant="secondary" size="sm" onClick={() => void state.reload()}>
                {t('common.retry')}
              </Button>
            }
          />
        ) : files.length === 0 && folders.length === 0 ? (
          <EmptyState
            compact
            title={t('project.files.emptyTitle')}
            description={t('project.files.emptyText')}
          />
        ) : filtered.length === 0 && search.trim() ? (
          <EmptyState
            compact
            title={t('project.files.searchEmptyTitle')}
            description={t('project.files.searchEmptyText')}
          />
        ) : (
          <WorkspaceFileTree
            files={filtered}
            folders={visibleFolders}
            rootLabel={projectName}
            persistKey={`project:${projectId}`}
            busy={busy}
            onDownload={(file) => void handleDownload(file)}
            onReplace={versionActions.requestReplace}
            onVersions={versionActions.openVersions}
            onDelete={(file) => setDeleteTarget({ kind: 'file', file })}
            onRename={(file) => openPrompt({ kind: 'rename-file', file })}
            onMove={(file) => openMove({ kind: 'file', file })}
            onView={setViewTarget}
            onRetry={(file) => void state.extract(file)}
            onRefresh={() => void state.reload()}
            onRenameFolder={(folder) => openPrompt({ kind: 'rename-folder', folder })}
            onMoveFolder={(folder) => openMove({ kind: 'folder', folder })}
            onDeleteFolder={askDeleteFolder}
            onUploadToFolder={(folder) => {
              setUploadFolder(folder)
              fileInputRef.current?.click()
            }}
          />
        )}
        </div>
      </div>

      <PromptDialog
        open={promptConfig !== null}
        title={promptConfig?.title ?? ''}
        label={promptConfig?.label ?? ''}
        initialValue={promptConfig?.initialValue ?? ''}
        confirmLabel={promptConfig?.confirmLabel}
        loading={busy !== null}
        error={dialogError}
        onConfirm={(value) => void handlePrompt(value)}
        onClose={() => {
          if (busy === null) {
            setDialogError(null)
            setPromptTarget(null)
          }
        }}
      />

      <MoveEntryDialog
        open={moveConfig !== null}
        title={moveConfig?.title ?? ''}
        description={moveConfig?.description}
        folders={folders}
        initialFolder={moveConfig?.initialFolder ?? ''}
        excludePrefix={moveConfig?.excludePrefix ?? null}
        busy={busy !== null}
        error={dialogError}
        onConfirm={(folder) => void handleMove(folder)}
        onClose={() => {
          if (busy === null) {
            setDialogError(null)
            setMoveTarget(null)
          }
        }}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title={
          deleteTarget?.kind === 'folder'
            ? t('project.files.deleteFolderTitle')
            : t('project.files.deleteTitle')
        }
        description={
          deleteTarget?.kind === 'file'
            ? t('project.files.deleteDescription', { name: deleteTarget.file.name })
            : deleteTarget?.kind === 'folder'
              ? deleteTarget.files > 0
                ? t('project.files.deleteFolderDescription', {
                    name: deleteTarget.folder,
                    count: deleteTarget.files,
                    size: formatFileSize(deleteTarget.bytes),
                  })
                : t('project.files.deleteEmptyFolderDescription', {
                    name: deleteTarget.folder,
                  })
              : ''
        }
        confirmLabel={
          deleteTarget?.kind === 'folder'
            ? t('project.files.deleteFolderConfirm')
            : t('project.files.deleteConfirm')
        }
        loading={busy !== null}
        onConfirm={() => void handleDelete()}
        onClose={() => {
          if (busy === null) {
            setDeleteTarget(null)
          }
        }}
      />

      <WorkspaceFilePreviewer
        projectId={projectId}
        files={files}
        file={viewTarget}
        onOpenFile={setViewTarget}
        onClose={() => setViewTarget(null)}
        onDownload={(file) => void handleDownload(file)}
      />
    </section>
  )
}
