import { useCallback, useEffect, useRef, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Conversation } from '../api/types'
import type { ConversationCacheApi } from './useConversationCache'

export interface ConversationState {
  conversation: Conversation | null
  loading: boolean
  error: string | null
  reload: () => Promise<void>
  apply: (conversation: Conversation) => void
}

export function useConversation(
  id: string | undefined,
  cache: ConversationCacheApi,
): ConversationState {
  const [conversation, setConversation] = useState<Conversation | null>(() =>
    id ? (cache.getEntry(id)?.conversation ?? null) : null,
  )
  const [loading, setLoading] = useState<boolean>(() => Boolean(id && !cache.getEntry(id)))
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)
  const currentIdRef = useRef(id)
  currentIdRef.current = id

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      if (!id) {
        setConversation(null)
        setLoading(false)
        setError(null)
        return
      }
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await conversationsApi.get(id, signal)
        if (requestIdRef.current === requestId && currentIdRef.current === id) {
          setConversation(data)
          cache.putConversation(id, data)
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
    [cache, id],
  )

  useEffect(() => {
    const controller = new AbortController()
    // Seed from the cache the moment an already-open tab is re-selected so the
    // switch renders instantly; a background refresh then quietly catches up.
    const cached = id ? cache.getEntry(id) : undefined
    if (id && cached) {
      setConversation(cached.conversation)
      setLoading(false)
    } else if (!id) {
      setConversation(null)
      setLoading(false)
    } else {
      setConversation(null)
      setLoading(true)
    }
    void load(controller.signal)
    return () => controller.abort()
  }, [cache, id, load])

  const apply = useCallback((next: Conversation): void => {
    if (currentIdRef.current === next.id) {
      setConversation(next)
    }
  }, [])

  return {
    conversation,
    loading,
    error,
    reload: useCallback(async () => load(), [load]),
    apply,
  }
}