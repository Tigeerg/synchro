import { useCallback, useEffect, useRef, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Message } from '../api/types'

const PAGE_SIZE = 50

export interface MessagesState {
  items: Message[]
  hasMore: boolean
  loading: boolean
  loadingOlder: boolean
  error: string | null
  reload: () => Promise<void>
  loadOlder: () => Promise<void>
}

export function useMessages(id: string | undefined): MessagesState {
  const [items, setItems] = useState<Message[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState(Boolean(id))
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const currentIdRef = useRef(id)
  currentIdRef.current = id

  const reload = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      if (!id) {
        setItems([])
        setHasMore(false)
        setLoading(false)
        setError(null)
        return
      }
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await conversationsApi.messages(id, { limit: PAGE_SIZE }, signal)
        if (requestIdRef.current === requestId && currentIdRef.current === id) {
          setItems(data.items)
          setHasMore(data.has_more)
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
    setItems([])
    setHasMore(false)
    void reload(controller.signal)
    return () => controller.abort()
  }, [reload])

  const loadOlder = useCallback(async (): Promise<void> => {
    const first = items[0]
    if (!id || !first || !hasMore || loadingOlder) {
      return
    }
    setLoadingOlder(true)
    setError(null)
    try {
      const data = await conversationsApi.messages(id, {
        beforeSequence: first.sequence,
        limit: PAGE_SIZE,
      })
      if (currentIdRef.current !== id) {
        return
      }
      setItems((current) => {
        const merged = new Map<string, Message>()
        for (const message of data.items) {
          merged.set(message.id, message)
        }
        for (const message of current) {
          merged.set(message.id, message)
        }
        return Array.from(merged.values()).sort((left, right) => left.sequence - right.sequence)
      })
      setHasMore(data.has_more)
    } catch (caught) {
      if (!isAbortError(caught) && currentIdRef.current === id) {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoadingOlder(false)
    }
  }, [hasMore, id, items, loadingOlder])

  return {
    items,
    hasMore,
    loading,
    loadingOlder,
    error,
    reload: useCallback(async () => reload(), [reload]),
    loadOlder,
  }
}
