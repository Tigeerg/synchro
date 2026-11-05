import { useCallback, useEffect, useRef, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Conversation } from '../api/types'

export interface ConversationFilters {
  q: string
  pinnedOnly: boolean
  showArchived: boolean
  tagId: string
}

export const EMPTY_FILTERS: ConversationFilters = {
  q: '',
  pinnedOnly: false,
  showArchived: false,
  tagId: '',
}

export interface ConversationsState {
  items: Conversation[]
  total: number
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
  replaceConversation: (conversation: Conversation) => void
  removeConversation: (id: string) => void
}

export function useConversations(filters: ConversationFilters): ConversationsState {
  const [items, setItems] = useState<Conversation[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await conversationsApi.list(
          {
            q: filters.q,
            pinned: filters.pinnedOnly ? true : undefined,
            archived: filters.showArchived,
            tagId: filters.tagId || undefined,
            limit: 50,
          },
          signal,
        )
        if (requestIdRef.current === requestId) {
          setItems(data.items)
          setTotal(data.total)
        }
      } catch (caught) {
        if (isAbortError(caught)) {
          return
        }
        if (requestIdRef.current === requestId) {
          setError(toUserMessage(caught))
        }
      } finally {
        if (requestIdRef.current === requestId) {
          setLoading(false)
        }
      }
    },
    [filters.q, filters.pinnedOnly, filters.showArchived, filters.tagId],
  )

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  const replaceConversation = useCallback((conversation: Conversation): void => {
    setItems((current) =>
      current.map((item) => (item.id === conversation.id ? conversation : item)),
    )
  }, [])

  const removeConversation = useCallback((id: string): void => {
    setItems((current) => current.filter((item) => item.id !== id))
    setTotal((current) => Math.max(0, current - 1))
  }, [])

  return {
    items,
    total,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
    replaceConversation,
    removeConversation,
  }
}
