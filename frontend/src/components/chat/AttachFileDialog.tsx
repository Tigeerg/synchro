import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractStatus, WorkspaceFile } from '../../api/types'
import { attachmentsApi, workspaceApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import { useWorkspaceFiles } from '../../hooks/useWorkspaceFiles'
import { filterWorkspaceFiles } from '../../lib/attachments'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, CheckIcon, FolderIcon, PlusIcon, SearchIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { cn } from '../../lib/cn'

interface AttachFileDialogProps {
  open: boolean
  onClose: () => void
  conversationId: string
  projectId: string | null
  /** File ids already bound to this conversation — shown disabled / marked. */
  attachedIds: string[]
  /** File id currently being attached, if any. */
  attachingId: string | null
  /** Attachment-scoped error (e.g. a duplicate) surfaced at the top of the dialog. */
  error: string | null
  onAttach: (fileId: string) => void
  /** Upload a file straight into the conversation (works with or without a project). */
  onUpload?: (file: File) => Promise<boolean>
}

export function AttachFileDialog({
  open,
  onClose,
  conversationId,
  projectId,
  attachedIds,
  attachingId,
  error,
  onAttach,
  onUpload,
}: AttachFileDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadedName, setUploadedName] = useState<string | null>(null)
  const [chatFiles, setChatFiles] = useState<WorkspaceFile[]>([])
  const [chatLoading, setChatLoading] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const project = useWorkspaceFiles(projectId ?? '')
  const files = projectId ? project.files : chatFiles
  const loading = projectId ? project.loading : chatLoading
  const loadError = projectId ? project.error : chatError

  // A chat without a project keeps its files in the hidden "Вложения" project;
  // list them so an already uploaded file can be attached without re-uploading.
  useEffect(() => {
    if (!open || projectId || !conversationId) {
      return
    }
    let cancelled = false
    setChatLoading(true)
    setChatError(null)
    attachmentsApi
      .files(conversationId)
      .then((data) => {
        if (!cancelled) {
          setChatFiles(data.items)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setChatError(t('project.files.loadErrorTitle'))
        }
      })
      .finally(() => {
        if (!cancelled) {
          setChatLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [conversationId, open, projectId, t])

  const attachedSet = useMemo(() => new Set(attachedIds), [attachedIds])
  const filtered = useMemo(() => filterWorkspaceFiles(files, query), [files, query])
  const grouped = useMemo(() => groupByDirectory(filtered), [filtered])

  async function handleUploadFile(file: File): Promise<void> {
    if (!projectId && !onUpload) {
      return
    }
    setUploadError(null)
    setUploadedName(null)
    setQuery('')
    setUploading(true)
    try {
      if (projectId) {
        const uploaded = await workspaceApi.upload(projectId, file)
        await project.reload()
        setUploadedName(file.name)
        onAttach(uploaded.id)
      } else if (onUpload) {
        const ok = await onUpload(file)
        if (ok) {
          setUploadedName(file.name)
        } else {
          setUploadError(t('attach.uploadError'))
        }
      }
    } catch (caught) {
      setUploadError(toUserMessage(caught))
    } finally {
      setUploading(false)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('attach.dialog.title')}
      description={t('attach.dialog.description')}
      size="md"
    >
      <div className="space-y-3">
        {projectId || onUpload ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="subtle"
              size="sm"
              icon={<PlusIcon className="h-4 w-4" />}
              loading={uploading}
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              aria-label={t('attach.upload')}
            >
              {uploading ? t('attach.uploading') : t('attach.upload')}
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              aria-label={t('attach.upload')}
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) {
                  void handleUploadFile(file)
                }
              }}
            />
            {uploading ? (
              <span className="text-sm text-content-muted" aria-busy="true">
                {t('attach.uploading')}{' '}
              </span>
            ) : null}
          </div>
        ) : (
          <p role="status" className="text-sm text-content-muted">
            {t('attach.needProject')}
          </p>
        )}

        {uploadError ? (
          <p role="alert" className="text-sm text-red-300">
            {uploadError}
          </p>
        ) : null}

        {uploadedName ? (
          <p
            role="status"
            className="flex items-center gap-2 rounded-xl border border-mint/25 bg-mint/10 px-3 py-2 text-sm text-mint-soft"
          >
            <CheckIcon className="h-4 w-4 shrink-0" />
            {t('attach.uploadSuccess', { name: uploadedName })}
          </p>
        ) : null}

        <div className="relative">
          <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-content-muted" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('attach.dialog.search')}
            aria-label={t('attach.dialog.search')}
            className={cn(
              'h-10 w-full rounded-xl border border-line bg-app/40 pl-9 pr-3 text-sm text-content placeholder:text-content-muted focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/30',
            )}
          />
        </div>

        {error ? (
          <p role="alert" className="text-sm text-red-300">
            {error}
          </p>
        ) : null}

        {loading && files.length === 0 ? (
          <div className="flex justify-center py-8">
            <Spinner size="sm" label={t('attach.dialog.loading')} />
          </div>
        ) : loadError && files.length === 0 ? (
          <EmptyState
            compact
            icon={<AlertIcon />}
            title={t('project.files.loadErrorTitle')}
            description={loadError}
          />
        ) : files.length === 0 ? (
          <EmptyState compact title={t('attach.dialog.empty')} />
        ) : filtered.length === 0 ? (
          <EmptyState compact title={t('attach.dialog.noResults')} />
        ) : (
          <div className="max-h-72 space-y-3 overflow-y-auto" aria-label={t('attach.dialog.title')}>
            {grouped.map((group) => (
              <div key={group.dir || '/'}>
                <p className="flex items-center gap-1 px-1 text-[11px] font-medium text-content-muted">
                  <FolderIcon className="h-3.5 w-3.5" />
                  {group.dir || '—'}
                </p>
                <ul className="mt-1 space-y-1">
                  {group.files.map((file) => {
                    const attached = attachedSet.has(file.id)
                    const busy = attachingId === file.id
                    return (
                      <li key={file.id}>
                        <button
                          type="button"
                          disabled={attached || busy}
                          onClick={() => onAttach(file.id)}
                          aria-label={
                            attached
                              ? `${file.name} — ${t('attach.dialog.alreadyAttached')}`
                              : t('attach.attachFile') + ': ' + file.name
                          }
                          className={cn(
                            'flex w-full items-center gap-2 rounded-xl border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                            attached
                              ? 'cursor-not-allowed border-line bg-elevated/[0.04]'
                              : 'border-line bg-surface-muted/60 hover:border-accent/40 hover:bg-elevated/[0.06]',
                          )}
                        >
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm text-content">{file.name}</span>
                            <span className="block truncate text-[11px] text-content-muted">
                              {file.path}
                            </span>
                          </span>
                          <span className="shrink-0 text-[11px] text-content-muted">
                            {formatFileSize(file.size_bytes)}
                          </span>
                          {attached ? (
                            <span className="inline-flex shrink-0 items-center gap-1 rounded-md bg-mint/15 px-1.5 py-0.5 text-[11px] font-medium text-mint-soft">
                              <CheckIcon className="h-3 w-3" />
                              {t('attach.dialog.alreadyAttached')}
                            </span>
                          ) : (
                            <StatusBadge status={file.extract_status} />
                          )}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ))}
          </div>
        )}

        <div className="flex justify-end">
          <Button variant="secondary" size="sm" onClick={onClose}>
            {t('common.done')}
          </Button>
        </div>
      </div>
    </Modal>
  )
}

function groupByDirectory(
  files: WorkspaceFile[],
): Array<{ dir: string; files: WorkspaceFile[] }> {
  const map = new Map<string, WorkspaceFile[]>()
  for (const file of files) {
    const slash = file.path.lastIndexOf('/')
    const dir = slash >= 0 ? file.path.slice(0, slash) : ''
    const bucket = map.get(dir) ?? []
    bucket.push(file)
    map.set(dir, bucket)
  }
  return [...map.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([dir, list]) => ({ dir, files: list }))
}

function StatusBadge({ status }: { status: ExtractStatus }): JSX.Element | null {
  const { t } = useTranslation()
  if (status === 'pending') {
    return (
      <span className="inline-flex shrink-0 items-center gap-1 rounded-md bg-amber-400/10 px-1.5 py-0.5 text-[11px] font-medium text-amber-200">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-300" />
        {t('attach.status.pending')}
      </span>
    )
  }
  if (status === 'failed') {
    return (
      <span className="inline-flex shrink-0 items-center rounded-md bg-red-500/10 px-1.5 py-0.5 text-[11px] font-medium text-red-200">
        {t('attach.status.failed')}
      </span>
    )
  }
  if (status === 'unsupported') {
    return (
      <span className="inline-flex shrink-0 items-center rounded-md bg-elevated/[0.08] px-1.5 py-0.5 text-[11px] font-medium text-content-muted">
        {t('attach.status.unsupported')}
      </span>
    )
  }
  return (
    <span className="inline-flex shrink-0 items-center rounded-md bg-mint/15 px-1.5 py-0.5 text-[11px] font-medium text-mint-soft">
      {t('attach.status.ready')}
    </span>
  )
}
