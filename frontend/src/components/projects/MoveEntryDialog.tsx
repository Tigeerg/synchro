import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isWithinFolder } from '../../lib/workspaceFiles'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

interface MoveEntryDialogProps {
  open: boolean
  /** Dialog title, e.g. "Переместить файл". */
  title: string
  /** Shown under the title (entry name and current place). */
  description?: string
  /** All folder paths in the project. */
  folders: string[]
  /** Currently selected destination ('' = root). */
  initialFolder: string
  /** Hide this folder and everything below it (moving a folder into itself). */
  excludePrefix?: string | null
  busy?: boolean
  /** Failure of the last submit, shown inside this dialog (BUG-035). */
  error?: string | null
  onConfirm: (folder: string) => void
  onClose: () => void
}

/**
 * Pick a destination folder (including root). Used for moving files and folders
 * on both desktop and touch devices, where drag-and-drop is unreliable.
 */
export function MoveEntryDialog({
  open,
  title,
  description,
  folders,
  initialFolder,
  excludePrefix = null,
  busy = false,
  error = null,
  onConfirm,
  onClose,
}: MoveEntryDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [target, setTarget] = useState(initialFolder)

  useEffect(() => {
    if (open) {
      setTarget(initialFolder)
    }
  }, [open, initialFolder])

  const options = useMemo(
    () => folders.filter((path) => !excludePrefix || !isWithinFolder(path, excludePrefix)),
    [folders, excludePrefix],
  )

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!busy) {
          onClose()
        }
      }}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>
            {t('common.cancel')}
          </Button>
          <Button
            variant="primary"
            size="sm"
            loading={busy}
            disabled={busy || target === initialFolder}
            onClick={() => onConfirm(target)}
          >
            {t('project.files.moveConfirm')}
          </Button>
        </>
      }
    >
      {error ? (
        <p
          role="alert"
          className="mb-3 rounded-lg border border-red-500/25 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {error}
        </p>
      ) : null}
      <label className="block space-y-1.5">
        <span className="block text-xs font-medium text-content-muted">
          {t('project.files.moveDestination')}
        </span>
        <select
          value={target}
          onChange={(event) => setTarget(event.target.value)}
          disabled={busy}
          className="h-10 w-full rounded-xl border border-line bg-surface/80 px-3 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-50"
        >
          <option value="">{t('project.files.moveRoot')}</option>
          {options.map((path) => (
            <option key={path} value={path}>
              {path}
            </option>
          ))}
        </select>
      </label>
    </Modal>
  )
}
