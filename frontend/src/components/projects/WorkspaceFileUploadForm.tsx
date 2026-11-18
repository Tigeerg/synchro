import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  type UploadValidationResult,
  validateUploadInput,
} from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { FolderPlusIcon, PlusIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

const VALIDATION_MESSAGES: Record<
  Exclude<UploadValidationResult, 'ready'>,
  `project.files.${string}`
> = {
  'no-file': 'project.files.noFile',
  'empty-file': 'project.files.emptyFile',
  'invalid-folder': 'project.files.invalidFolder',
}

interface WorkspaceFileUploadFormProps {
  busy: boolean
  onUpload: (file: File, folder: string) => Promise<boolean>
  /** Existing folders offered as a dropdown (free text is still allowed). */
  folders?: string[]
}

export function WorkspaceFileUploadForm({
  busy,
  onUpload,
  folders = [],
}: WorkspaceFileUploadFormProps): JSX.Element {
  const { t } = useTranslation()
  const [folder, setFolder] = useState('')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  async function handleUpload(): Promise<void> {
    if (busy) {
      return
    }
    const validation = validateUploadInput(selectedFile, folder)
    if (validation !== 'ready') {
      setFormError(t(VALIDATION_MESSAGES[validation]))
      return
    }
    setFormError(null)
    const file = selectedFile
    if (file) {
      const ok = await onUpload(file, folder)
      if (ok) {
        setSelectedFile(null)
        setFolder('')
        if (fileInputRef.current) {
          fileInputRef.current.value = ''
        }
      }
    }
  }

  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
      <label
        className="inline-flex h-9 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-xl border border-line bg-elevated/[0.08] px-3 text-sm font-medium text-content transition-colors hover:border-line hover:bg-elevated/[0.12] disabled:cursor-not-allowed disabled:opacity-50"
        aria-disabled={busy}
      >
        <input
          ref={fileInputRef}
          type="file"
          className="sr-only"
          aria-label={t('project.files.selectAria')}
          disabled={busy}
          onChange={(event) => {
            setSelectedFile(event.target.files?.[0] ?? null)
            setFormError(null)
          }}
        />
        {busy ? <Spinner size="sm" /> : <PlusIcon className="h-4 w-4" />}
        {t('project.files.upload')}
      </label>
      <div className="flex-1 space-y-1.5 sm:max-w-xs">
        <label htmlFor="project-file-folder" className="block text-xs text-content-muted">
          {t('project.files.folderLabel')}
        </label>
        <input
          id="project-file-folder"
          type="text"
          list="project-folder-options"
          value={folder}
          disabled={busy}
          onChange={(event) => {
            setFolder(event.target.value)
            setFormError(null)
          }}
          placeholder={t('project.files.folderPlaceholder')}
          className="h-10 w-full rounded-xl border border-line bg-surface/80 px-3 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
        />
        <datalist id="project-folder-options">
          {folders.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
      </div>
      <Button
        variant="primary"
        loading={busy}
        disabled={busy}
        onClick={() => void handleUpload()}
        icon={<FolderPlusIcon className="h-4 w-4" />}
      >
        {t('project.files.uploadButton')}
      </Button>
      {formError ? (
        <p
          role="alert"
          className="text-sm text-red-200 sm:flex sm:w-full sm:items-center"
        >
          {formError}
        </p>
      ) : null}
    </div>
  )
}