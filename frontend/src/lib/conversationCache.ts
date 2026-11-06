import type { Conversation, Message } from '../api/types'

/**
 * In-memory cache of open chats (a conversation plus its first message page)
 * so switching between already-open tabs is instant instead of re-fetching and
 * blanking the panel. Entries are evicted oldest-first when the cap is reached.
 */
export const MAX_CONVERSATION_CACHE = 12

export interface ConversationCacheEntry {
  conversation: Conversation | null
  messages: Message[]
  hasMore: boolean
}

export type ConversationCache = Map<string, ConversationCacheEntry>

/**
 * Composite key scopes cached data to the active user. Switching accounts (or
 * logging out) uses a fresh key space, so an account can never read another
 * account's cached chats.
 */
export function conversationCacheKey(userId: string | null, conversationId: string): string {
  return `${userId ?? 'anonymous'}:${conversationId}`
}

export function createConversationCache(): ConversationCache {
  return new Map()
}

/**
 * Read an entry and refresh its recency so the LRU eviction drops the least
 * recently used chat, not merely the oldest inserted one.
 */
export function cacheGet(cache: ConversationCache, key: string): ConversationCacheEntry | undefined {
  const entry = cache.get(key)
  if (!entry) {
    return undefined
  }
  cache.delete(key)
  cache.set(key, entry)
  return entry
}

export function cachePut(
  cache: ConversationCache,
  key: string,
  entry: ConversationCacheEntry,
): ConversationCache {
  cache.delete(key)
  cache.set(key, entry)
  evictOldest(cache)
  return cache
}

export function cacheRemove(cache: ConversationCache, key: string): ConversationCache {
  cache.delete(key)
  return cache
}

export function cacheClear(cache: ConversationCache): ConversationCache {
  cache.clear()
  return cache
}

function evictOldest(cache: ConversationCache): void {
  if (cache.size <= MAX_CONVERSATION_CACHE) {
    return
  }
  const oldest = cache.keys().next()
  if (!oldest.done && oldest.value !== undefined) {
    cache.delete(oldest.value)
  }
}