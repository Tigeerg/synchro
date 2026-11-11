import type { Conversation, Message } from '../api/types'

/**
 * In-memory cache of open chats (a conversation plus its first message page)
 * so switching between already-open tabs is instant instead of re-fetching and
 * blanking the panel. Entries are evicted oldest-first when the cap is reached.
 */
export const MAX_CONVERSATION_CACHE = 12
/** Cap for small-screen / coarse-pointer devices to limit RAM and GC pressure. */
export const MOBILE_CONVERSATION_CACHE_LIMIT = 3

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

interface MatchMediaLike {
  matchMedia?: (query: string) => { matches: boolean }
}

/**
 * Detect a phone: coarse pointer (touch) combined with a narrow viewport. We
 * deliberately avoid "mobile" UA sniffing and only consult matchMedia, so the
 * value is cheap and reflects the actual device class. Testable by passing a
 * fake window-like object.
 */
export function isMobileDevice(
  windowLike: MatchMediaLike | undefined = typeof window !== 'undefined' ? window : undefined,
): boolean {
  if (!windowLike || typeof windowLike.matchMedia !== 'function') {
    return false
  }
  return windowLike.matchMedia('(pointer: coarse) and (max-width: 767px)').matches
}

/** Conversation cache cap for the current (or an injected) device class. */
export function conversationCacheLimit(isMobile: boolean = isMobileDevice()): number {
  return isMobile ? MOBILE_CONVERSATION_CACHE_LIMIT : MAX_CONVERSATION_CACHE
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
  limit: number = MAX_CONVERSATION_CACHE,
): ConversationCache {
  cache.delete(key)
  cache.set(key, entry)
  evictOldest(cache, limit)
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

function evictOldest(cache: ConversationCache, limit: number): void {
  if (cache.size <= limit) {
    return
  }
  const oldest = cache.keys().next()
  if (!oldest.done && oldest.value !== undefined) {
    cache.delete(oldest.value)
  }
}