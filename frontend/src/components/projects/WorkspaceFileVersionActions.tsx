import { useTranslation } from 'react-i18next'
import type { WorkspaceFileActions } from '../../hooks/useWorkspaceFileActions'
import type { WorkspaceFilesState } from '../../hooks/useWorkspaceFiles'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CloseIcon } from '../ui/Icons'
import { WorkspaceFileVersionsDialog } from './WorkspaceFileVersionsDialog'

interface WorkspaceFileVersionActionsProps {
  projectId: string
  state: WorkspaceFilesState
  actions: WorkspaceFileActions
}

/**
 * Shared overlay layer for project files: hidden replacement input, replace
 * confirmation, version history dialog and the status notice.
 */
export function WorkspaceFileVersionActions({
  projectId,
  state,
  actions,
}: WorkspaceFileVersionActionsProps): JSX.Element {
  const { t } = useTranslation()
  const busy = actions.replaceBusy || state.busy?.kind === 'replace'
  const alertMessage =
    actions.error && actions.error !== state.actionError ? actions.error : null

  return (
    <>
      <input
        ref={actions.inputRef}
        type="file"
        className="sr-only"
        aria-label={t('project.files.replaceSelectAria')}
        onChange={(event) => {
          actions.handleReplacementSelected(event.target.files)
          event.target.value = ''
        }}
      />
      {alertMessage ? (
        <p
          role="alert"
          className="mt-2 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <span className="min-w-0 flex-1">{alertMessage}</span>
          <button
            type="button"
            onClick={actions.dismissError}
            aria-label={t('common.close')}
            className="shrink-0 text-red-200/70 hover:text-red-100"
          >
            <CloseIcon className="h-3.5 w-3.5" />
          </button>
        </p>
      ) : null}
      {actions.notice ? (
        <p
          role="status"
          className="mt-2 flex items-center gap-2 rounded-xl border border-accent/30 bg-accent/[0.06] px-3 py-2 text-sm text-accent-soft"
        >
          <span className="min-w-0 flex-1">{actions.notice}</span>
          <button
            type="button"
            onClick={actions.dismissNotice}
            aria-label={t('common.close')}
            className="shrink-0 text-accent-soft/70 hover:text-accent-soft"
          >
            <CloseIcon className="h-3.5 w-3.5" />
          </button>
        </p>
      ) : null}
      <ConfirmDialog
        open={actions.pendingReplace !== null}
        title={
          actions.pendingReplace
            ? t('project.files.replaceTitle', { name: actions.pendingReplace.file.name })
            : ''
        }
        description={t('project.files.replaceDescription')}
        confirmLabel={t('project.files.replaceConfirm')}
        cancelLabel={t('common.cancel')}
        danger={false}
        loading={busy}
        onConfirm={() => void actions.confirmReplace()}
        onClose={() => {
          if (!busy) {
            actions.cancelReplace()
          }
        }}
      />
      <WorkspaceFileVersionsDialog
        open={actions.versionsTarget !== null}
        projectId={projectId}
        file={actions.versionsTarget}
        onClose={actions.closeVersions}
      />
    </>
  )
}
