import { useCallback, useEffect, useRef, useState } from 'react'
import { projectsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { ProjectDetail } from '../api/types'

export interface ProjectState {
  project: ProjectDetail | null
  loading: boolean
  error: string | null
  reload: () => Promise<void>
  apply: (project: ProjectDetail) => void
}

export function useProject(id: string | undefined): ProjectState {
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [loading, setLoading] = useState(Boolean(id))
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const currentIdRef = useRef(id)
  currentIdRef.current = id

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      if (!id) {
        setProject(null)
        setLoading(false)
        setError(null)
        return
      }
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await projectsApi.get(id, signal)
        if (requestIdRef.current === requestId && currentIdRef.current === id) {
          setProject(data)
        }
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        if (requestIdRef.current === requestId && currentIdRef.current === id) {
          setError(toUserMessage(caught))
        }
      } finally {
        if (requestIdRef.current === requestId && currentIdRef.current === id) {
          setLoading(false)
        }
      }
    },
    [id],
  )

  useEffect(() => {
    const controller = new AbortController()
    setProject(null)
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  const apply = useCallback((next: ProjectDetail): void => {
    if (currentIdRef.current === next.id) {
      setProject(next)
    }
  }, [])

  return {
    project,
    loading,
    error,
    reload: useCallback(async () => load(), [load]),
    apply,
  }
}
