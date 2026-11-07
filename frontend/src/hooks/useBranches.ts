import { useCallback, useEffect, useRef, useState } from 'react'
import { branchesApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { BranchRead } from '../api/types'

export interface BranchesState {
  branches: BranchRead[]
  loading: boolean
  error: string | null
  reload: () => Promise<void>
}

/**
 * Loads the branch catalogue of one conversation. Branch contents and mutations
 * (merge/delete) live in `BranchCard`; this hook owns the list shown in the
 * main feed and refreshes it after stream/merge/delete so counts stay current.
 */
export function useBranches(conversationId: string | undefined): BranchesState {
  const [branches, setBranches] = useState<BranchRead[]>([])
  const [loading, setLoading] = useState<boolean>(Boolean(conversationId))
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const currentIdRef = useRef(conversationId)
  currentIdRef.current = conversationId

  const reload = useCallback(async (): Promise<void> => {
    if (!currentIdRef.current) {
      setBranches([])
      setLoading(false)
      setError(null)
      return
    }
    const id = currentIdRef.current
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const data = await branchesApi.list(id)
      if (requestIdRef.current === requestId && currentIdRef.current === id) {
        setBranches(data.items)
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
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void reload()
    return () => controller.abort()
  }, [conversationId, reload])

  return { branches, loading, error, reload }
}
