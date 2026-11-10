// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConversationContext } from '../api/types'
import { useConversationContext } from './useConversationContext'

vi.mock('../api/endpoints', () => ({
  conversationsApi: {
    context: vi.fn(),
  },
}))

import { conversationsApi } from '../api/endpoints'
import { ApiError } from '../api/errors'

const mockedContext = vi.mocked(conversationsApi.context)

function contextFixture(overrides: Partial<ConversationContext> = {}): ConversationContext {
  return {
    model: 'deepseek-v4-flash-0731',
    used_tokens: 12800,
    limit_tokens: 128000,
    percent: 10,
    parts: { system: 200, memory: 100, recent: 12000, attachments: 400, rules: 100 },
    ...overrides,
  }
}

describe('useConversationContext', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('loads the context fill once the chat id and message count are known', async () => {
    mockedContext.mockResolvedValue(contextFixture())
    const { result } = renderHook(() =>
      useConversationContext('conv-1', 3, 'deepseek-v4-flash-0731'),
    )
    await waitFor(() => expect(result.current.context?.percent).toBe(10))
    expect(mockedContext).toHaveBeenCalledWith('conv-1', expect.any(AbortSignal))
  })

  it('keeps context null until both id and message count are present', () => {
    const missingCount = renderHook(() => useConversationContext('conv-1', undefined, 'm'))
    const missingId = renderHook(() => useConversationContext(undefined, 3, 'm'))
    expect(missingCount.result.current.context).toBeNull()
    expect(missingId.result.current.context).toBeNull()
  })

  it('hides the indicator quietly when the fetch fails (e.g. 404 for another user)', async () => {
    mockedContext.mockRejectedValue(new ApiError('not found', 404))
    const { result } = renderHook(() => useConversationContext('conv-2', 3, 'm'))
    await waitFor(() => expect(mockedContext).toHaveBeenCalled())
    act(() => {
      // Let the rejected promise settle the state.
      return undefined
    })
    await waitFor(() => expect(result.current.context).toBeNull())
  })

  it('re-fetches after a settled reply (message count grows) and on model change', async () => {
    mockedContext.mockResolvedValue(contextFixture())
    const { rerender } = renderHook(({ id, count, model }) =>
      useConversationContext(id, count, model),
      { initialProps: { id: 'conv-1', count: 2, model: 'a' } },
    )
    await waitFor(() => expect(mockedContext).toHaveBeenCalledTimes(1))

    // A new assistant reply increases the message count → refetch.
    rerender({ id: 'conv-1', count: 3, model: 'a' })
    await waitFor(() => expect(mockedContext).toHaveBeenCalledTimes(2))

    // Switching the model re-fetches too.
    rerender({ id: 'conv-1', count: 3, model: 'b' })
    await waitFor(() => expect(mockedContext).toHaveBeenCalledTimes(3))
  })
})