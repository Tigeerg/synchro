import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../../api/types'
import { formatRelativeDate } from '../../lib/format'
import { formatFileSize } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { ArrowDownIcon, TrashIcon } from '../ui/Icons'

interface WorkspaceFileRowProps {
  file: WorkspaceFile
  busyFor: 'download' | 'delete' | null
  anyBusy: boolean
  onDownload: () => void
  onDelete: () => void
}

export function WorkspaceFileRow({
  file,
  busyFor,
  anyBusy,
  onDownload,
  onDelete,
}: WorkspaceFileRowProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <li
      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2"
      aria-label={t('project.files.fileAria', {
        name: file.name,
        size: formatFileSize(file.size_bytes),
      })}
    >
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-slate-200" title={file.path}>
          {file.name}
        </p>
        <p className="text-[11px] text-slate-500">
          {formatFileSize(file.size_bytes)} · {formatRelativeDate(file.created_at)}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1">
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
      </div>
    </li>
  )
}