import { useCallback, useEffect, useRef, useState } from 'react'
import { workspaceApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { ExtractedText, WorkspaceFile, WorkspaceFileList } from '../api/types'
import {
  EXTRACT_POLL_INTERVAL_MS,
  nextPollPlan,
  shouldPollExtract,
} from '../lib/extract'
import { isDocumentHidden } from '../lib/visibility'

export type FileBusy =
  | { kind: 'upload' }
  | { kind: 'download'; id: string }
  | { kind: 'delete'; id: string }
  | { kind: 'extract'; id: string }
  | null

export interface WorkspaceFilesState {
  files: WorkspaceFile[]
  total: number
  usedBytes: number
  limits: WorkspaceFileList['limits'] | null
  loading: boolean
  error: string | null
  busy: FileBusy
  actionError: string | null
  reload: () => Promise<void>
  upload: (file: File, folder: string) => Promise<boolean>
  download: (file: WorkspaceFile) => Promise<Blob>
  remove: (file: WorkspaceFile) => Promise<boolean>
  extract: (file: WorkspaceFile) => Promise<boolean>
  fetchText: (file: WorkspaceFile) => Promise<ExtractedText>
}

export function useWorkspaceFiles(projectId: string): WorkspaceFilesState {
  const [files, setFiles] = useState<WorkspaceFile[]>([])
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
  projectIdRef.current = projectId
  filesRef.current = files

  const load = useCallback(async (signal?: AbortSignal): Promise<boolean> => {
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
      setFiles(data.items)
      setTotal(data.total)
      setUsedBytes(data.used_bytes)
      setLimits(data.limits)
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
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, projectId])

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
        setFiles(data.items)
        setTotal(data.total)
        setUsedBytes(data.used_bytes)
        setLimits(data.limits)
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
  }, [files, projectId])

  const reload = useCallback(async (): Promise<void> => {
    await load()
  }, [load])

  const upload = useCallback(
    async (file: File, folder: string): Promise<boolean> => {
      setActionError(null)
      setBusy({ kind: 'upload' })
      try {
        await workspaceApi.upload(projectIdRef.current, file, folder || undefined)
        return await load()
      } catch (caught) {
        setActionError(toUserMessage(caught))
        return false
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
    async (file: WorkspaceFile): Promise<boolean> => {
      setActionError(null)
      setBusy({ kind: 'delete', id: file.id })
      try {
        await workspaceApi.remove(projectIdRef.current, file.id)
        return await load()
      } catch (caught) {
        setActionError(toUserMessage(caught))
        return false
      } finally {
        setBusy(null)
      }
    },
    [load],
  )

  const extract = useCallback(
    async (file: WorkspaceFile): Promise<boolean> => {
      setActionError(null)
      setBusy({ kind: 'extract', id: file.id })
      try {
        await workspaceApi.extract(projectIdRef.current, file.id)
        return await load()
      } catch (caught) {
        setActionError(toUserMessage(caught))
        return false
      } finally {
        setBusy(null)
      }
    },
    [load],
  )

  const fetchText = useCallback(async (file: WorkspaceFile): Promise<ExtractedText> => {
    setActionError(null)
    return workspaceApi.extractedText(projectIdRef.current, file.id)
  }, [])

  return {
    files,
    total,
    usedBytes,
    limits,
    loading,
    error,
    busy,
    actionError,
    reload,
    upload,
    download,
    remove,
    extract,
    fetchText,
  }
}