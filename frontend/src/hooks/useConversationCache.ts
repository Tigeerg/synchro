import { useCallback, useMemo, useRef } from 'react'
import {
  cacheClear,
  cacheGet,
  cachePut,
  cacheRemove,
  conversationCacheKey,
  conversationCacheLimit,
  createConversationCache,
  isMobileDevice,
  type ConversationCache,
  type ConversationCacheEntry,
} from '../lib/conversationCache'
import type { Conversation, Message } from '../api/types'

export interface ConversationCacheApi {
  getEntry: (conversationId: string) => ConversationCacheEntry | undefined
  putConversation: (
    conversationId: string,
    conversation: NonNullable<ConversationCacheEntry['conversation']>,
  ) => void
  putMessages: (conversationId: string, messages: Message[], hasMore: boolean) => void
  remove: (conversationId: string) => void
  clear: () => void
}

/**
 * Holds the in-memory chat cache scoped to the active user. Switching accounts
 * or logging out swaps to a fresh cache so one user's data never leaks to the
 * next. Reads happen synchronously during render (via `getEntry`) so an
 * already-open tab renders its cached data on the first frame.
 */
export function useConversationCache(userId: string | null): ConversationCacheApi {
  const cacheRef = useRef<ConversationCache>(createConversationCache())

  // Keep the cap small on phones so a handful of open chats do not each pin a
  // full message array in RAM (BUG-006). Stable for the component's lifetime.
  const cacheLimit = useMemo(() => conversationCacheLimit(isMobileDevice()), [])

  // Scope the cache to the current user; login, logout and account switching
  // must never reuse another account's cached conversations.
  const previousUserRef = useRef(userId)
  if (previousUserRef.current !== userId) {
    previousUserRef.current = userId
    cacheRef.current = createConversationCache()
  }

  const keyFor = useCallback(
    (conversationId: string) => conversationCacheKey(userId, conversationId),
    [userId],
  )

  const getEntry = useCallback(
    (conversationId: string) => cacheGet(cacheRef.current, keyFor(conversationId)),
    [keyFor],
  )

  const putConversation = useCallback(
    (conversationId: string, conversation: Conversation) => {
      const key = keyFor(conversationId)
      const existing = cacheGet(cacheRef.current, key)
      cachePut(cacheRef.current, key, {
        conversation,
        messages: existing?.messages ?? [],
        hasMore: existing?.hasMore ?? false,
      }, cacheLimit)
    },
    [cacheLimit, keyFor],
  )

  const putMessages = useCallback(
    (conversationId: string, messages: Message[], hasMore: boolean) => {
      const key = keyFor(conversationId)
      const existing = cacheGet(cacheRef.current, key)
      cachePut(cacheRef.current, key, {
        conversation: existing?.conversation ?? null,
        messages,
        hasMore,
      }, cacheLimit)
    },
    [cacheLimit, keyFor],
  )

  const remove = useCallback(
    (conversationId: string) => {
      cacheRemove(cacheRef.current, keyFor(conversationId))
    },
    [keyFor],
  )

  const clear = useCallback(() => {
    cacheClear(cacheRef.current)
  }, [])

  return useMemo(
    () => ({ getEntry, putConversation, putMessages, remove, clear }),
    [getEntry, putConversation, putMessages, remove, clear],
  )
}