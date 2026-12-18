import { useCallback, useEffect, useRef, useState } from 'react'
import { workspaceApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { ExtractedText, WorkspaceFile, WorkspaceFileList } from '../api/types'
import {
  EXTRACT_POLL_INTERVAL_MS,
  nextPollPlan,
  shouldPollExtract,
} from '../lib/extract'
import { collectFolderPaths } from '../lib/workspaceFiles'
import { isDocumentHidden } from '../lib/visibility'

export type FileBusy =
  | { kind: 'upload' }
  | { kind: 'replace'; id: string }
  | { kind: 'download'; id: string }
  | { kind: 'delete'; id: string }
  | { kind: 'extract'; id: string }
  | { kind: 'rename'; id: string }
  | { kind: 'move'; id: string }
  /** Folder operation keyed by the folder path (create, rename, delete). */
  | { kind: 'folder'; id: string }
  | null

export interface UploadOutcome {
  ok: boolean
  file: WorkspaceFile | null
  error: string | null
}

export interface ReplaceFileOutcome {
  ok: boolean
  file: WorkspaceFile | null
  unchanged: boolean
  error: string | null
}

export interface WorkspaceFilesState {
  files: WorkspaceFile[]
  /** Every folder path, including empty ones (marker-only). */
  folders: string[]
  total: number
  usedBytes: number
  limits: WorkspaceFileList['limits'] | null
  loading: boolean
  error: string | null
  busy: FileBusy
  actionError: string | null
  reload: () => Promise<void>
  upload: (file: File, folder: string) => Promise<UploadOutcome>
  /** Replace a file with a new version (or return the unchanged current row). */
  replaceFile: (file: WorkspaceFile, replacement: File) => Promise<ReplaceFileOutcome>
  download: (file: WorkspaceFile) => Promise<Blob>
  remove: (file: WorkspaceFile) => Promise<boolean>
  extract: (file: WorkspaceFile) => Promise<boolean>
  fetchText: (file: WorkspaceFile) => Promise<ExtractedText>
  /** Create an empty folder. */
  createFolder: (folder: string) => Promise<boolean>
  /** Rename a file in place (keeps its folder). */
  renameFile: (file: WorkspaceFile, name: string) => Promise<boolean>
  /** Move a file to another folder ('' = root). */
  moveFile: (file: WorkspaceFile, folder: string) => Promise<boolean>
  /** Rename or move a folder with its contents. */
  renameFolder: (oldPath: string, newPath: string) => Promise<boolean>
  /** Delete a folder and every file inside it. */
  removeFolder: (folder: string) => Promise<boolean>
  /** Last write failure message (read synchronously after a false result). */
  lastWriteError: () => string | null
  clearActionError: () => void
}

export function useWorkspaceFiles(projectId: string): WorkspaceFilesState {
  const [files, setFiles] = useState<WorkspaceFile[]>([])
  const [reportedFolders, setReportedFolders] = useState<string[]>([])
  const [total, setTotal] = useState(0)
  const [usedBytes, setUsedBytes] = useState(0)
  const [limits, setLimits] = useState<WorkspaceFileList['limits'] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<FileBusy>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const projectIdRef = useRef(projectId)
  const filesRef = useRef<WorkspaceFile[]>(files)
  // Written by runWrite so a dialog can show the failure inside itself.
  const lastWriteErrorRef = useRef<string | null>(null)
  projectIdRef.current = projectId
  filesRef.current = files

  const applyList = useCallback((data: WorkspaceFileList): void => {
    setFiles(data.items)
    setReportedFolders(data.folders ?? [])
    setTotal(data.total)
    setUsedBytes(data.used_bytes)
    setLimits(data.limits)
  }, [])

  const clear = useCallback((): void => {
    setFiles([])
    setReportedFolders([])
    setTotal(0)
    setUsedBytes(0)
    setLimits(null)
    setError(null)
    setLoading(false)
  }, [])

  // No project (e.g. projectless chat): keep the state empty without issuing a
  // request for an empty project id.
  const load = useCallback(
    async (signal?: AbortSignal): Promise<boolean> => {
      if (!projectIdRef.current) {
        requestIdRef.current += 1
        pollDeadlineRef.current = null
        clear()
        return false
      }
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      // A fresh list load re-arms the polling window (manual refresh, upload, retry).
      pollDeadlineRef.current = null
      setLoading(true)
      setError(null)
      try {
        const data = await workspaceApi.list(projectIdRef.current, signal)
        if (requestIdRef.current !== requestId) {
          return false
        }
        applyList(data)
        setLoading(false)
        return true
      } catch (caught) {
        if (isAbortError(caught)) {
          return false
        }
        if (requestIdRef.current === requestId) {
          setError(toUserMessage(caught))
          setLoading(false)
        }
        return false
      }
    },
    [applyList, clear],
  )

  useEffect(() => {
    if (!projectId) {
      clear()
      return undefined
    }
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [clear, load, projectId])

  // Polls any still-pending extraction via the lightweight file-list endpoint
  // (it already carries extract_status) until a terminal status is reached, the
  // hard deadline expires, or the component unmounts. The deadline lives in a
  // ref so effect restarts or list refreshes cannot extend the 30s ceiling.
  const pollDeadlineRef = useRef<number | null>(null)
  useEffect(() => {
    const hasPending = files.some((file) => shouldPollExtract(file.extract_status))
    const plan = nextPollPlan(hasPending, pollDeadlineRef.current, Date.now())
    pollDeadlineRef.current = plan.deadline
    if (!plan.shouldPoll) {
      // Idle (no pending) or the window already expired: stop polling.
      return
    }

    let stopped = false
    const pollList = async (): Promise<void> => {
      const needed = filesRef.current.some((file) => shouldPollExtract(file.extract_status))
      if (!needed) {
        return
      }
      const next = nextPollPlan(true, pollDeadlineRef.current, Date.now())
      if (!next.shouldPoll) {
        pollDeadlineRef.current = next.deadline
        return
      }
      pollDeadlineRef.current = next.deadline
      try {
        const data = await workspaceApi.list(projectIdRef.current)
        // Merge fresh statuses without flipping the list loading spinner.
        applyList(data)
      } catch (caught) {
        // Transient network problem: leave pending and retry on the next tick.
        if (!isAbortError(caught)) {
          setActionError((current) => current ?? toUserMessage(caught))
        }
      }
    }

    const intervalId = window.setInterval(() => {
      if (stopped) {
        window.clearInterval(intervalId)
        return
      }
      if (isDocumentHidden()) {
        // Background tab/PWA: do not poll the network while hidden (BUG-007).
        return
      }
      void pollList()
    }, EXTRACT_POLL_INTERVAL_MS)

    // On returning to a visible tab, catch up on any extraction that finished
    // while we were paused so the user sees fresh statuses immediately.
    const onVisible = (): void => {
      if (isDocumentHidden()) {
        return
      }
      if (filesRef.current.some((file) => shouldPollExtract(file.extract_status))) {
        void pollList()
      }
    }
    document.addEventListener('visibilitychange', onVisible)

    return () => {
      stopped = true
      window.clearInterval(intervalId)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [applyList, files, projectId])

  const reload = useCallback(async (): Promise<void> => {
    await load()
  }, [load])

  const runWrite = useCallback(
    async (nextBusy: FileBusy, work: () => Promise<void>): Promise<boolean> => {
      setActionError(null)
      lastWriteErrorRef.current = null
      setBusy(nextBusy)
      try {
        await work()
        return await load()
      } catch (caught) {
        const message = toUserMessage(caught)
        lastWriteErrorRef.current = message
        setActionError(message)
        return false
      } finally {
        setBusy(null)
      }
    },
    [load],
  )

  const upload = useCallback(
    async (file: File, folder: string): Promise<UploadOutcome> => {
      setActionError(null)
      lastWriteErrorRef.current = null
      setBusy({ kind: 'upload' })
      try {
        const uploaded = await workspaceApi.upload(
          projectIdRef.current,
          file,
          folder || undefined,
        )
        const reloaded = await load()
        if (!reloaded) {
          return { ok: false, file: uploaded, error: null }
        }
        return { ok: true, file: uploaded, error: null }
      } catch (caught) {
        const message = toUserMessage(caught)
        lastWriteErrorRef.current = message
        setActionError(message)
        return { ok: false, file: null, error: message }
      } finally {
        setBusy(null)
      }
    },
    [load],
  )

  const replaceFile = useCallback(
    async (file: WorkspaceFile, replacement: File): Promise<ReplaceFileOutcome> => {
      setActionError(null)
      lastWriteErrorRef.current = null
      setBusy({ kind: 'replace', id: file.id })
      try {
        const updated = await workspaceApi.replaceFile(
          projectIdRef.current,
          file.id,
          replacement,
        )
        const unchanged =
          updated.id === file.id &&
          (updated.version ?? 1) === (file.version ?? 1)
        await load()
        return { ok: true, file: updated, unchanged, error: null }
      } catch (caught) {
        const message = toUserMessage(caught)
        lastWriteErrorRef.current = message
        setActionError(message)
        return { ok: false, file: null, unchanged: false, error: message }
      } finally {
        setBusy(null)
      }
    },
    [load],
  )

  const download = useCallback(async (file: WorkspaceFile): Promise<Blob> => {
    setActionError(null)
    setBusy({ kind: 'download', id: file.id })
    try {
      return await workspaceApi.download(projectIdRef.current, file.id)
    } catch (caught) {
      setActionError(toUserMessage(caught))
      throw caught
    } finally {
      setBusy(null)
    }
  }, [])

  const remove = useCallback(
    (file: WorkspaceFile): Promise<boolean> =>
      runWrite({ kind: 'delete', id: file.id }, async () => {
        await workspaceApi.remove(projectIdRef.current, file.id)
      }),
    [runWrite],
  )

  const extract = useCallback(
    (file: WorkspaceFile): Promise<boolean> =>
      runWrite({ kind: 'extract', id: file.id }, async () => {
        await workspaceApi.extract(projectIdRef.current, file.id)
      }),
    [runWrite],
  )

  const fetchText = useCallback(async (file: WorkspaceFile): Promise<ExtractedText> => {
    setActionError(null)
    return workspaceApi.extractedText(projectIdRef.current, file.id)
  }, [])

  const createFolder = useCallback(
    (folder: string): Promise<boolean> =>
      runWrite({ kind: 'folder', id: folder }, async () => {
        await workspaceApi.createFolder(projectIdRef.current, folder)
      }),
    [runWrite],
  )

  const renameFile = useCallback(
    (file: WorkspaceFile, name: string): Promise<boolean> =>
      runWrite({ kind: 'rename', id: file.id }, async () => {
        await workspaceApi.updateFile(projectIdRef.current, file.id, { name })
      }),
    [runWrite],
  )

  const moveFile = useCallback(
    (file: WorkspaceFile, folder: string): Promise<boolean> =>
      runWrite({ kind: 'move', id: file.id }, async () => {
        await workspaceApi.updateFile(projectIdRef.current, file.id, { folder })
      }),
    [runWrite],
  )

  const renameFolder = useCallback(
    (oldPath: string, newPath: string): Promise<boolean> =>
      runWrite({ kind: 'folder', id: oldPath }, async () => {
        await workspaceApi.updateFolder(projectIdRef.current, oldPath, newPath)
      }),
    [runWrite],
  )

  const removeFolder = useCallback(
    (folder: string): Promise<boolean> =>
      runWrite({ kind: 'folder', id: folder }, async () => {
        await workspaceApi.removeFolder(projectIdRef.current, folder)
      }),
    [runWrite],
  )

  const clearActionError = useCallback(() => {
    lastWriteErrorRef.current = null
    setActionError(null)
  }, [])

  const lastWriteError = useCallback(() => lastWriteErrorRef.current, [])

  return {
    files,
    folders: collectFolderPaths(files, reportedFolders),
    total,
    usedBytes,
    limits,
    loading,
    error,
    busy,
    actionError,
    reload,
    upload,
    replaceFile,
    download,
    remove,
    extract,
    fetchText,
    createFolder,
    renameFile,
    moveFile,
    renameFolder,
    removeFolder,
    lastWriteError,
    clearActionError,
  }
}
