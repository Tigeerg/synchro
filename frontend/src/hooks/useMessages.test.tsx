// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Message } from '../api/types'
import type { ConversationCacheApi } from './useConversationCache'
import { useMessages } from './useMessages'

const messagesApi = vi.hoisted(() => vi.fn())

vi.mock('../api/endpoints', () => ({
  conversationsApi: { messages: messagesApi },
}))

function message(id: string, sequence: number): Message {
  return {
    id,
    conversation_id: 'c1',
    sequence,
    role: 'user',
    content: `message ${sequence}`,
    model: null,
    created_at: '2026-01-01T00:00:00Z',
  } as unknown as Message
}

function cacheWith(entry?: { messages: Message[]; hasMore: boolean }): ConversationCacheApi {
  return {
    getEntry: vi.fn(() =>
      entry ? { conversation: null, messages: entry.messages, hasMore: entry.hasMore } : undefined,
    ),
    putConversation: vi.fn(),
    putMessages: vi.fn(),
    remove: vi.fn(),
    clear: vi.fn(),
  }
}

describe('useMessages history', () => {
  beforeEach(() => {
    messagesApi.mockReset()
    messagesApi.mockResolvedValue({ items: [], has_more: false })
  })

  it('renders the cached page immediately and refreshes it quietly', async () => {
    const cache = cacheWith({ messages: [message('m1', 1)], hasMore: true })
    messagesApi.mockResolvedValue({ items: [message('m1', 1), message('m2', 2)], has_more: false })

    const { result } = renderHook(() => useMessages('c1', cache))

    expect(result.current.items.map((item) => item.id)).toEqual(['m1'])
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(['m1', 'm2']))
    expect(cache.putMessages).toHaveBeenCalledWith('c1', expect.any(Array), false)
  })

  it('loads older pages, removes duplicates and keeps sequence order', async () => {
    const cache = cacheWith({ messages: [message('m3', 3)], hasMore: true })
    messagesApi.mockResolvedValueOnce({ items: [message('m3', 3)], has_more: true })
    messagesApi.mockResolvedValueOnce({
      items: [message('m2', 2), message('m1', 1), message('m3', 3)],
      has_more: false,
    })

    const { result } = renderHook(() => useMessages('c1', cache))
    await waitFor(() => expect(messagesApi).toHaveBeenCalledTimes(1))

    await act(async () => {
      await result.current.loadOlder()
    })

    expect(result.current.items.map((item) => item.id)).toEqual(['m1', 'm2', 'm3'])
    expect(result.current.hasMore).toBe(false)
  })

  it('ignores a late response for a chat that is no longer open', async () => {
    const cache = cacheWith()
    let resolveA: (value: { items: Message[]; has_more: boolean }) => void = () => {}
    const slowA = new Promise<{ items: Message[]; has_more: boolean }>((resolve) => {
      resolveA = resolve
    })
    messagesApi.mockImplementation((id: string) => {
      if (id === 'a') {
        return slowA
      }
      return Promise.resolve({ items: [message('b1', 1)], has_more: false })
    })

    const { result, rerender } = renderHook(({ id }) => useMessages(id, cache), {
      initialProps: { id: 'a' },
    })
    rerender({ id: 'b' })
    await waitFor(() => expect(result.current.items.map((item) => item.id)).toEqual(['b1']))

    await act(async () => {
      resolveA({ items: [message('a1', 1)], has_more: false })
      await slowA
    })

    expect(result.current.items.map((item) => item.id)).toEqual(['b1'])
  })
})
