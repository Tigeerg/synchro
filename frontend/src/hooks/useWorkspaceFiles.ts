import { useCallback, useEffect, useRef, useState } from 'react'
import { workspaceApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { WorkspaceFile, WorkspaceFileList } from '../api/types'

export type FileBusy =
  | { kind: 'upload' }
  | { kind: 'download'; id: string }
  | { kind: 'delete'; id: string }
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
  projectIdRef.current = projectId

  const load = useCallback(async (signal?: AbortSignal): Promise<boolean> => {
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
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
  }
}