import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import { useWorkspaceFiles } from '../../hooks/useWorkspaceFiles'
import { formatNumber } from '../../lib/format'
import { formatFileSize, groupWorkspaceFiles } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { WorkspaceFilePreviewer } from './WorkspaceFilePreviewer'
import { WorkspaceFileTree } from './WorkspaceFileTree'
import { WorkspaceFileUploadForm } from './WorkspaceFileUploadForm'

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function ProjectFilesSection({
  projectId,
  projectName,
}: {
  projectId: string
  projectName: string
}): JSX.Element {
  const { t } = useTranslation()
  const state = useWorkspaceFiles(projectId)
  const { files, total, usedBytes, limits, loading, error, busy, actionError } = state
  const [deleteTarget, setDeleteTarget] = useState<WorkspaceFile | null>(null)
  const [viewTarget, setViewTarget] = useState<WorkspaceFile | null>(null)
  const tree = useMemo(() => groupWorkspaceFiles(files), [files])

  async function handleDownload(file: WorkspaceFile): Promise<void> {
    try {
      const blob = await state.download(file)
      triggerBlobDownload(blob, file.name)
    } catch {
      // actionError is set by the hook; the alert below surfaces it.
    }
  }

  async function handleDeleteConfirm(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    await state.remove(deleteTarget)
    setDeleteTarget(null)
  }

  function handleView(file: WorkspaceFile): void {
    setViewTarget(file)
  }

  function handleViewClose(): void {
    setViewTarget(null)
  }

  return (
    <section aria-labelledby="project-files-title">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 id="project-files-title" className="text-sm font-semibold text-content">
            {t('project.files.title')}
          </h2>
          {limits ? (
            <span className="text-[11px] text-content-muted">
              {t('project.files.storageUsed', {
                used: formatFileSize(usedBytes),
                total: formatFileSize(limits.max_project_bytes),
              })}
            </span>
          ) : null}
        </div>
        <span className="text-[11px] text-content-muted">
          {t('project.files.count', {
            count: total,
            formattedCount: formatNumber(total),
          })}
        </span>
      </div>

      <div className="mt-3">
        <WorkspaceFileUploadForm
          busy={busy !== null}
          onUpload={state.upload}
          folders={tree.folders.map((folder) => folder.name)}
        />

        {actionError ? (
          <p
            role="alert"
            className="mt-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            {actionError}
          </p>
        ) : null}
      </div>

      <div className="mt-4">
        {loading && files.length === 0 ? (
          <div className="flex justify-center py-8">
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
        ) : files.length === 0 ? (
          <EmptyState
            compact
            title={t('project.files.emptyTitle')}
            description={t('project.files.emptyText')}
          />
        ) : (
          <WorkspaceFileTree
            root={tree.root}
            folders={tree.folders}
            rootLabel={projectName}
            busy={busy}
            onDownload={(file) => void handleDownload(file)}
            onDelete={(file) => setDeleteTarget(file)}
            onView={handleView}
            onRetry={(file) => void state.extract(file)}
            onRefresh={() => void state.reload()}
          />
        )}
      </div>

      <ConfirmDialog
        open={deleteTarget !== null}
        title={t('project.files.deleteTitle')}
        description={t('project.files.deleteDescription', { name: deleteTarget?.name ?? '' })}
        confirmLabel={t('project.files.deleteConfirm')}
        loading={busy?.kind === 'delete' && busy.id === deleteTarget?.id}
        onConfirm={() => void handleDeleteConfirm()}
        onClose={() => setDeleteTarget(null)}
      />

      <WorkspaceFilePreviewer
        projectId={projectId}
        file={viewTarget}
        onClose={handleViewClose}
        onDownload={(file) => void handleDownload(file)}
      />
    </section>
  )
}