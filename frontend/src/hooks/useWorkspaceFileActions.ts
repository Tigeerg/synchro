import { useCallback, useRef, useState, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import type { WorkspaceFile } from '../api/types'
import type { WorkspaceFilesState } from './useWorkspaceFiles'

export interface PendingReplace {
  file: WorkspaceFile
  replacement: File
}

export interface WorkspaceFileActions {
  inputRef: RefObject<HTMLInputElement>
  pendingReplace: PendingReplace | null
  versionsTarget: WorkspaceFile | null
  notice: string | null
  error: string | null
  replaceBusy: boolean
  requestReplace: (file: WorkspaceFile) => void
  handleReplacementSelected: (files: FileList | null) => void
  confirmReplace: () => Promise<void>
  cancelReplace: () => void
  dismissError: () => void
  openVersions: (file: WorkspaceFile) => void
  closeVersions: () => void
  showNotice: (message: string) => void
  dismissNotice: () => void
}

/**
 * Shared replace/version actions for the project file manager and the chat
 * files panel. Keeps the hidden replacement file input, confirm state, version
 * dialog target and status notice in one place.
 */
export function useWorkspaceFileActions(state: WorkspaceFilesState): WorkspaceFileActions {
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  const pickTargetRef = useRef<WorkspaceFile | null>(null)
  const [pendingReplace, setPendingReplace] = useState<PendingReplace | null>(null)
  const [versionsTarget, setVersionsTarget] = useState<WorkspaceFile | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const requestReplace = useCallback((file: WorkspaceFile) => {
    setError(null)
    pickTargetRef.current = file
    if (inputRef.current) {
      inputRef.current.value = ''
      inputRef.current.click()
    }
  }, [])

  const handleReplacementSelected = useCallback((files: FileList | null) => {
    const target = pickTargetRef.current
    pickTargetRef.current = null
    const replacement = files && files.length > 0 ? files[0] : null
    if (!target || !replacement) {
      return
    }
    setError(null)
    setNotice(null)
    setPendingReplace({ file: target, replacement })
  }, [])

  const cancelReplace = useCallback(() => {
    setPendingReplace(null)
  }, [])

  const confirmReplace = useCallback(async () => {
    if (!pendingReplace) {
      return
    }
    const { file, replacement } = pendingReplace
    const result = await state.replaceFile(file, replacement)
    setPendingReplace(null)
    if (result.ok) {
      setError(null)
      setNotice(
        result.unchanged
          ? t('project.files.replaceUnchanged')
          : t('project.files.replaceSuccess', {
              version: result.file?.version ?? (file.version ?? 1) + 1,
            }),
      )
    } else {
      setNotice(null)
      setError(result.error ?? t('project.files.replaceError'))
    }
  }, [pendingReplace, state, t])

  const dismissError = useCallback(() => {
    setError(null)
  }, [])

  const openVersions = useCallback((file: WorkspaceFile) => {
    setVersionsTarget(file)
  }, [])

  const closeVersions = useCallback(() => {
    setVersionsTarget(null)
  }, [])

  const showNotice = useCallback((message: string) => {
    setError(null)
    setNotice(message)
  }, [])

  const dismissNotice = useCallback(() => {
    setNotice(null)
  }, [])

  return {
    inputRef,
    pendingReplace,
    versionsTarget,
    notice,
    error,
    replaceBusy: state.busy?.kind === 'replace',
    requestReplace,
    handleReplacementSelected,
    confirmReplace,
    cancelReplace,
    dismissError,
    openVersions,
    closeVersions,
    showNotice,
    dismissNotice,
  }
}
