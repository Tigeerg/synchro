import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ExtractStatus } from '../../api/types'
import { useWorkspaceFiles } from '../../hooks/useWorkspaceFiles'
import { filterWorkspaceFiles } from '../../lib/attachments'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, CheckIcon, SearchIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { Spinner } from '../ui/Spinner'
import { cn } from '../../lib/cn'

interface AttachFileDialogProps {
  open: boolean
  onClose: () => void
  projectId: string | null
  /** File ids already bound to this conversation — shown disabled / marked. */
  attachedIds: string[]
  /** File id currently being attached, if any. */
  attachingId: string | null
  /** Attachment-scoped error (e.g. a duplicate) surfaced at the top of the dialog. */
  error: string | null
  onAttach: (fileId: string) => void
}

export function AttachFileDialog({
  open,
  onClose,
  projectId,
  attachedIds,
  attachingId,
  error,
  onAttach,
}: AttachFileDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const project = useWorkspaceFiles(projectId ?? '')
  const { files, loading, error: loadError } = project

  const attachedSet = useMemo(() => new Set(attachedIds), [attachedIds])
  const filtered = useMemo(() => filterWorkspaceFiles(files, query), [files, query])

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('attach.dialog.title')}
      description={t('attach.dialog.description')}
      size="md"
    >
      <div className="space-y-3">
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
          <ul className="max-h-72 space-y-1 overflow-y-auto" aria-label={t('attach.dialog.title')}>
            {filtered.map((file) => {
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

function StatusBadge({ status }: { status: ExtractStatus }): JSX.Element | null {
  const { t } = useTranslation()
  if (status === 'pending' || status === 'unsupported') {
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
  return (
    <span className="inline-flex shrink-0 items-center rounded-md bg-mint/15 px-1.5 py-0.5 text-[11px] font-medium text-mint-soft">
      {t('attach.status.ready')}
    </span>
  )
}
