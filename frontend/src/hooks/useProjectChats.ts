import { useCallback, useEffect, useRef, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Conversation } from '../api/types'

const PAGE_SIZE = 100

export interface ProjectChatsState {
  items: Conversation[]
  loading: boolean
  error: string | null
  reload: () => Promise<void>
}

/**
 * Loads a project's chats on demand (when its accordion opens) and caches the
 * result in memory so collapsing and re-expanding is instant. The cache is
 * keyed by user + project id so switching accounts cannot surface another
 * user's chats.
 */
export function useProjectChats(
  projectId: string,
  load: boolean,
  userId: string | null,
): ProjectChatsState {
  const cacheRef = useRef<Record<string, Conversation[]>>({})
  const currentKey = `${userId ?? 'anonymous'}:${projectId}`
  const [items, setItems] = useState<Conversation[]>(() => cacheRef.current[currentKey] ?? [])
  const [loading, setLoading] = useState(() => !cacheRef.current[currentKey])
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const currentIdRef = useRef(projectId)
  currentIdRef.current = projectId

  const loadFn = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      if (!projectId) {
        return
      }
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await conversationsApi.list({ projectId, limit: PAGE_SIZE }, signal)
        if (requestIdRef.current === requestId && currentIdRef.current === projectId) {
          setItems(data.items)
          cacheRef.current = { ...cacheRef.current, [currentKey]: data.items }
        }
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        if (requestIdRef.current === requestId && currentIdRef.current === projectId) {
          setError(toUserMessage(caught))
        }
      } finally {
        if (requestIdRef.current === requestId && currentIdRef.current === projectId) {
          setLoading(false)
        }
      }
    },
    [currentKey, projectId],
  )

  useEffect(() => {
    if (!load) {
      return
    }
    const controller = new AbortController()
    const cached = cacheRef.current[currentKey]
    if (cached) {
      setItems(cached)
      setLoading(false)
    } else {
      setLoading(true)
    }
    void loadFn(controller.signal)
    return () => controller.abort()
  }, [currentKey, load, loadFn])

  return {
    items,
    loading,
    error,
    reload: useCallback(async () => loadFn(), [loadFn]),
  }
}