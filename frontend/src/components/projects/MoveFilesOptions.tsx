import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import type { ChatFilesStrategy } from '../../api/types'
import { controlClassName } from '../ui/Input'

export interface MoveFilesFile {
  path: string
  name: string
}

interface MoveFilesOptionsProps {
  strategy: ChatFilesStrategy | null
  onStrategyChange: (strategy: ChatFilesStrategy) => void
  files: MoveFilesFile[]
  folders: string[]
  mapping: Record<string, string>
  onMappingChange: (mapping: Record<string, string>) => void
  /** Per-file sorting needs a single chat and at least one project folder. */
  allowSort?: boolean
  /** Explains why sorting is unavailable (bulk move). */
  sortHint?: string
  disabled?: boolean
}

/**
 * Files policy for moving a chat with attachments into a non-empty project
 * (B1-UI). Mirrors the server strategies: root, separate chat folder, or a
 * per-file mapping into existing project folders.
 */
export function MoveFilesOptions({
  strategy,
  onStrategyChange,
  files,
  folders,
  mapping,
  onMappingChange,
  allowSort = true,
  sortHint,
  disabled = false,
}: MoveFilesOptionsProps): JSX.Element {
  const { t } = useTranslation()
  const groupName = useId()
  const sortAvailable = allowSort && folders.length > 0

  const options: Array<{
    value: ChatFilesStrategy
    label: string
    hint: string
    enabled: boolean
  }> = [
    {
      value: 'root',
      label: t('project.moveFilesRoot'),
      hint: t('project.moveFilesRootHint'),
      enabled: true,
    },
    {
      value: 'chat_folder',
      label: t('project.moveFilesChatFolder'),
      hint: t('project.moveFilesChatFolderHint'),
      enabled: true,
    },
    {
      value: 'sort',
      label: t('project.moveFilesSort'),
      hint: sortAvailable
        ? t('project.moveFilesSortHint')
        : (sortHint ?? t('project.moveFilesNoFolders')),
      enabled: sortAvailable,
    },
  ]

  function select(value: ChatFilesStrategy): void {
    onStrategyChange(value)
  }

  return (
    <fieldset className="space-y-2 text-sm" disabled={disabled}>
      <legend className="text-sm font-medium text-content">
        {t('project.moveFilesTitle')}
      </legend>
      <p className="text-xs leading-5 text-content-muted">{t('project.moveFilesHint')}</p>
      <div className="space-y-2" role="radiogroup" aria-label={t('project.moveFilesTitle')}>
        {options.map((option) => {
          const active = strategy === option.value
          return (
            <label
              key={option.value}
              className={[
                'flex cursor-pointer items-start gap-2.5 rounded-xl border px-3 py-2.5 transition-colors',
                active
                  ? 'border-accent/50 bg-accent-soft/[0.08]'
                  : 'border-line bg-app/40 hover:bg-elevated/[0.06]',
                option.enabled ? '' : 'cursor-not-allowed opacity-60',
              ].join(' ')}
            >
              <input
                type="radio"
                name={groupName}
                value={option.value}
                checked={active}
                disabled={!option.enabled || disabled}
                onChange={() => select(option.value)}
                className="mt-0.5 h-4 w-4 shrink-0 accent-cyan-400"
              />
              <span className="min-w-0">
                <span className="block text-sm text-content">{option.label}</span>
                <span className="mt-0.5 block text-[11px] leading-4 text-content-muted">
                  {option.hint}
                </span>
              </span>
            </label>
          )
        })}
      </div>

      {strategy === 'sort' && sortAvailable ? (
        <div className="max-h-60 space-y-2 overflow-y-auto rounded-xl border border-line bg-app/40 p-3">
          {files.map((file) => (
            <label key={file.path} className="flex items-center gap-2.5">
              <span
                className="min-w-0 flex-1 truncate text-xs text-content"
                title={file.path}
              >
                {file.path}
              </span>
              <select
                value={mapping[file.path] ?? ''}
                onChange={(event) =>
                  onMappingChange({ ...mapping, [file.path]: event.target.value })
                }
                className={`${controlClassName} max-w-[13rem]`}
                aria-label={file.name}
                disabled={disabled}
              >
                <option value="">{t('project.moveFilesFolderRoot')}</option>
                {folders.map((folder) => (
                  <option key={folder} value={folder}>
                    {folder}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      ) : null}
    </fieldset>
  )
}
