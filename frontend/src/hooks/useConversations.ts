import { useCallback, useEffect, useRef, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Conversation } from '../api/types'

const PAGE_SIZE = 50

export interface ConversationFilters {
  q: string
  pinnedOnly: boolean
  showArchived: boolean
  tagId: string
  projectId: string
}

export const EMPTY_FILTERS: ConversationFilters = {
  q: '',
  pinnedOnly: false,
  showArchived: false,
  tagId: '',
  projectId: '',
}

/**
 * The default chat list shows only chats without a project. When a project
 * filter or the archive is active we list that scope instead, so the server
 * is told not to restrict to unassigned chats.
 */
function unassignedOnly(filters: ConversationFilters): boolean {
  return filters.projectId === '' && !filters.showArchived
}

export interface ConversationsState {
  items: Conversation[]
  total: number
  loading: boolean
  loadingMore: boolean
  hasMore: boolean
  error: string | null
  refresh: () => Promise<void>
  loadMore: () => Promise<void>
  replaceConversation: (conversation: Conversation) => void
  removeConversation: (id: string) => void
}

export function useConversations(filters: ConversationFilters): ConversationsState {
  const [items, setItems] = useState<Conversation[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setLoadingMore(false)
      setError(null)
      try {
        const data = await conversationsApi.list(
          {
            q: filters.q,
            pinned: filters.pinnedOnly ? true : undefined,
            archived: filters.showArchived,
            tagId: filters.tagId || undefined,
            projectId: filters.projectId || undefined,
            unassigned: unassignedOnly(filters),
            limit: PAGE_SIZE,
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
    [filters.q, filters.pinnedOnly, filters.showArchived, filters.tagId, filters.projectId],
  )

  const loadMore = useCallback(async (): Promise<void> => {
    if (loading || loadingMore || items.length >= total) {
      return
    }
    const requestId = requestIdRef.current
    setLoadingMore(true)
    setError(null)
    try {
      const data = await conversationsApi.list({
        q: filters.q,
        pinned: filters.pinnedOnly ? true : undefined,
        archived: filters.showArchived,
        tagId: filters.tagId || undefined,
        projectId: filters.projectId || undefined,
        unassigned: unassignedOnly(filters),
        limit: PAGE_SIZE,
        offset: items.length,
      })
      if (requestIdRef.current === requestId) {
        setItems((current) => {
          const seen = new Set(current.map((item) => item.id))
          return [...current, ...data.items.filter((item) => !seen.has(item.id))]
        })
        setTotal(data.total)
      }
    } catch (caught) {
      if (!isAbortError(caught) && requestIdRef.current === requestId) {
        setError(toUserMessage(caught))
      }
    } finally {
      if (requestIdRef.current === requestId) {
        setLoadingMore(false)
      }
    }
  }, [
    filters.q,
    filters.pinnedOnly,
    filters.showArchived,
    filters.tagId,
    filters.projectId,
    items.length,
    total,
    loading,
    loadingMore,
  ])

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
    loadingMore,
    hasMore: items.length < total,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
    loadMore,
    replaceConversation,
    removeConversation,
  }
}
