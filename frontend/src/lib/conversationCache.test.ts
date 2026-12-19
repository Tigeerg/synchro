import { describe, expect, it } from 'vitest'
import {
  cacheClear,
  cacheGet,
  cachePut,
  cacheRemove,
  conversationCacheKey,
  conversationCacheLimit,
  createConversationCache,
  isMobileDevice,
  MAX_CONVERSATION_CACHE,
  MOBILE_CONVERSATION_CACHE_LIMIT,
  type ConversationCacheEntry,
} from './conversationCache'
import type { Conversation, Message } from '../api/types'

function makeConversation(id: string): Conversation {
  return {
    id,
    title: `Chat ${id}`,
    mode: 'standard',
    model: 'mock',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 0,
    project_id: null,
    agent_key: null,
    preset_key: null,
    project_name: null,
    provider_profile_id: null,
    style: null,
    image_model: null,
    research_mode: false,
    plan_mode: false,
    critic_mode: false,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
}

function makeMessage(id: string): Message {
  return {
    id,
    conversation_id: 'c',
    sequence: 1,
    role: 'user',
    content: 'hi',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-01-01T00:00:00Z',
  }
}

function entry(id: string, count = 1): ConversationCacheEntry {
  return {
    conversation: makeConversation(id),
    messages: Array.from({ length: count }, (_, index) => makeMessage(`m-${index}`)),
    hasMore: false,
  }
}

describe('conversationCacheKey', () => {
  it('scopes the key to the user id', () => {
    expect(conversationCacheKey('user-a', 'chat-1')).toBe('user-a:chat-1')
    expect(conversationCacheKey('user-b', 'chat-1')).toBe('user-b:chat-1')
    expect(conversationCacheKey('user-a', 'chat-1')).not.toBe(conversationCacheKey('user-b', 'chat-1'))
  })

  it('uses a safe key for anonymous sessions', () => {
    expect(conversationCacheKey(null, 'chat-1')).toBe('anonymous:chat-1')
  })
})

describe('cachePut / cacheGet', () => {
  it('stores and returns an entry', () => {
    const cache = createConversationCache()
    cachePut(cache, 'chat-1', entry('chat-1'))
    expect(cacheGet(cache, 'chat-1')?.conversation?.id).toBe('chat-1')
    expect(cacheGet(cache, 'chat-1')?.messages).toHaveLength(1)
  })

  it('returns undefined for a missing key', () => {
    expect(cacheGet(createConversationCache(), 'missing')).toBeUndefined()
  })

  it('overwrites an existing entry in place', () => {
    const cache = createConversationCache()
    cachePut(cache, 'chat-1', entry('a', 2))
    cachePut(cache, 'chat-1', entry('b', 3))
    expect(cacheGet(cache, 'chat-1')?.conversation?.id).toBe('b')
    expect(cache.size).toBe(1)
  })

  it('preserves a stored message page when only the conversation is refreshed', () => {
    const cache = createConversationCache()
    cachePut(cache, 'chat-1', entry('chat-1', 2))
    cachePut(cache, 'chat-1', entry('chat-1', 1))
    expect(cacheGet(cache, 'chat-1')?.messages).toHaveLength(1)
  })
})

describe('LRU eviction', () => {
  it('crops the oldest entry when the cap is exceeded', () => {
    const cache = createConversationCache()
    for (let index = 0; index <= MAX_CONVERSATION_CACHE; index += 1) {
      cachePut(cache, `chat-${index}`, entry(`chat-${index}`))
    }
    expect(cache.size).toBe(MAX_CONVERSATION_CACHE)
    // The first inserted chat-0 is the least recently used and must be gone.
    expect(cache.get('chat-0')).toBeUndefined()
    expect(cache.get('chat-1')).toBeDefined()
    expect(cache.get(`chat-${MAX_CONVERSATION_CACHE}`)).toBeDefined()
  })

  it('keeps a recently-read entry instead of evicting it', () => {
    const cache = createConversationCache()
    for (let index = 0; index < MAX_CONVERSATION_CACHE; index += 1) {
      cachePut(cache, `chat-${index}`, entry(`chat-${index}`))
    }
    // Touch the oldest, then insert a new one: chat-0 must survive, chat-1 goes.
    cacheGet(cache, 'chat-0')
    cachePut(cache, 'new', entry('new'))
    expect(cache.get('chat-0')).toBeDefined()
    expect(cache.get('chat-1')).toBeUndefined()
    expect(cache.get('new')).toBeDefined()
  })
})

describe('device-based cache limit', () => {
  it('returns the desktop cap off a phone', () => {
    expect(conversationCacheLimit(false)).toBe(MAX_CONVERSATION_CACHE)
  })

  it('returns the smaller cap on a coarse-pointer small screen', () => {
    expect(conversationCacheLimit(true)).toBe(MOBILE_CONVERSATION_CACHE_LIMIT)
    expect(MOBILE_CONVERSATION_CACHE_LIMIT).toBeLessThan(MAX_CONVERSATION_CACHE)
  })

  it('detects a coarse-pointer small screen via matchMedia', () => {
    expect(isMobileDevice({ matchMedia: () => ({ matches: true }) })).toBe(true)
    expect(isMobileDevice({ matchMedia: () => ({ matches: false }) })).toBe(false)
    expect(isMobileDevice({})).toBe(false)
  })

  it('evicts to the provided mobile cap', () => {
    const cache = createConversationCache()
    for (let index = 0; index < MAX_CONVERSATION_CACHE; index += 1) {
      cachePut(cache, `chat-${index}`, entry(`chat-${index}`), MOBILE_CONVERSATION_CACHE_LIMIT)
    }
    expect(cache.size).toBe(MOBILE_CONVERSATION_CACHE_LIMIT)
    expect(cache.get('chat-0')).toBeUndefined()
    // The most recently inserted chats (9, 10, 11) survive the LRU crop.
    expect(cache.get(`chat-${MAX_CONVERSATION_CACHE - 1}`)).toBeDefined()
    expect(cache.get(`chat-${MAX_CONVERSATION_CACHE - 2}`)).toBeDefined()
  })
})

describe('cacheRemove / cacheClear', () => {
  it('removes a single entry', () => {
    const cache = createConversationCache()
    cachePut(cache, 'a', entry('a'))
    cachePut(cache, 'b', entry('b'))
    cacheRemove(cache, 'a')
    expect(cache.get('a')).toBeUndefined()
    expect(cache.get('b')).toBeDefined()
  })

  it('clears every entry', () => {
    const cache = createConversationCache()
    cachePut(cache, 'a', entry('a'))
    cachePut(cache, 'b', entry('b'))
    cacheClear(cache)
    expect(cache.size).toBe(0)
  })
})