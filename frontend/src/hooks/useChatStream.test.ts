// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useChatStream, useChatStreams, type SendMessageInput } from './useChatStream'

const { streamChatMessage } = vi.hoisted(() => ({ streamChatMessage: vi.fn() }))

vi.mock('../api/stream', () => ({ streamChatMessage }))

interface Deferred {
  resolve: () => void
  promise: Promise<{ completed: boolean; errored: boolean }>
}

function deferred(): Deferred {
  let resolve: () => void = () => {}
  const promise = new Promise<{ completed: boolean; errored: boolean }>((done) => {
    resolve = () => done({ completed: true, errored: false })
  })
  return { resolve, promise }
}

function makeInput(overrides: Partial<SendMessageInput> = {}): SendMessageInput {
  return {
    conversationId: 'c1',
    content: 'hello',
    model: 'mock',
    sequence: 10,
    onSettled: async () => {},
    ...overrides,
  }
}

describe('useChatStream queue', () => {
  const pending: Deferred[] = []

  beforeEach(() => {
    pending.length = 0
    streamChatMessage.mockReset()
    streamChatMessage.mockImplementation(() => {
      const d = deferred()
      pending.push(d)
      return d.promise
    })
  })

  it('queues a message while streaming without starting a second stream', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    expect(result.current.streaming).toBe(true)
    expect(streamChatMessage).toHaveBeenCalledTimes(1)

    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    expect(result.current.streaming).toBe(true)
    expect(streamChatMessage).toHaveBeenCalledTimes(1)
    expect(result.current.queue).toHaveLength(1)
    expect(result.current.queue[0].content).toBe('B')

    pending[0].resolve()
    await act(async () => {})
    // A resolved and B is now streaming; the queue is drained and empty.
    expect(result.current.streaming).toBe(true)
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
    expect(result.current.queue).toHaveLength(0)
  })

  it('drains in FIFO order and assigns monotonically increasing sequences', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'C' }))
    })
    expect(result.current.queue.map((item) => item.content)).toEqual(['B', 'C'])
    expect(result.current.queue.map((item) => item.sequence)).toEqual([11, 12])

    pending[0].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
    expect(streamChatMessage.mock.calls[1]?.[1]).toBe('B')
    expect(result.current.streaming).toBe(true)

    // While B is streaming, enqueue D: it keeps growing past the existing items.
    act(() => {
      void result.current.send(makeInput({ content: 'D' }))
    })
    expect(result.current.queue.map((item) => item.content)).toEqual(['C', 'D'])
    expect(result.current.queue.map((item) => item.sequence)).toEqual([12, 13])

    pending[1].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(3)
    expect(streamChatMessage.mock.calls[2]?.[1]).toBe('C')

    pending[2].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(4)
    expect(streamChatMessage.mock.calls[3]?.[1]).toBe('D')

    pending[3].resolve()
    await act(async () => {})
    expect(result.current.streaming).toBe(false)
    expect(result.current.queue).toHaveLength(0)
  })

  it('cancelQueueItem removes the item while preserving the rest of the order', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'C' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'D' }))
    })

    const cId = result.current.queue.find((item) => item.content === 'C')?.id
    expect(cId).toBeDefined()
    act(() => {
      result.current.cancelQueueItem(cId as string)
    })

    expect(result.current.queue.map((item) => item.content)).toEqual(['B', 'D'])
    expect(result.current.queue[0].sequence).toBe(11)
    expect(result.current.queue[1].sequence).toBe(13)

    pending[0].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
    expect(streamChatMessage.mock.calls[1]?.[1]).toBe('B')
  })

  it('drains fully after a mid-flush cancel and never sends the cancelled item', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'C' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'D' }))
    })
    expect(result.current.queue.map((item) => item.content)).toEqual(['B', 'C', 'D'])

    // A completes; B is now draining and C/D remain queued.
    pending[0].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
    expect(streamChatMessage.mock.calls[1]?.[1]).toBe('B')
    expect(result.current.queue.map((item) => item.content)).toEqual(['C', 'D'])

    // Cancel C while B is streaming.
    const cId = result.current.queue.find((item) => item.content === 'C')?.id
    expect(cId).toBeDefined()
    act(() => {
      result.current.cancelQueueItem(cId as string)
    })
    expect(result.current.queue.map((item) => item.content)).toEqual(['D'])

    // B finishes -> only D drains, then the queue empties. C is never sent.
    pending[1].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(3)
    expect(streamChatMessage.mock.calls[2]?.[1]).toBe('D')
    expect(result.current.queue).toHaveLength(0)

    const sentContents = streamChatMessage.mock.calls.map((call) => call[1])
    expect(sentContents).not.toContain('C')

    pending[2].resolve()
    await act(async () => {})
    expect(result.current.streaming).toBe(false)
    expect(streamChatMessage).toHaveBeenCalledTimes(3)
  })

  it('stop clears the queue and sends nothing afterwards', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    expect(result.current.queue).toHaveLength(1)

    act(() => {
      result.current.stop()
    })
    expect(result.current.queue).toHaveLength(0)

    pending[0].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(1)
    expect(result.current.streaming).toBe(false)
  })

  it('reset (chat change) drops the queue and stops draining', async () => {
    const { result } = renderHook(() => useChatStream())

    await act(async () => {
      void result.current.send(makeInput({ content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ content: 'B' }))
    })
    expect(result.current.queue).toHaveLength(1)

    act(() => {
      result.current.reset()
    })
    expect(result.current.queue).toHaveLength(0)
    expect(result.current.streaming).toBe(false)

    pending[0].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(1)
  })
})

interface StreamHandlersLike {
  onMeta?: (meta: { conversation_id: string; user_message_id: string; model: string }) => void
  onDelta?: (text: string) => void
  onTool?: (event: { phase: string; skill: string; status: string }) => void
  onDone?: (done: { message_id: string }) => void
  onError?: (error: { code: string; message: string }) => void
}

describe('useChatStreams manager (per-chat streams)', () => {
  const pending: Deferred[] = []
  const handlersList: StreamHandlersLike[] = []
  const signals: (AbortSignal | undefined)[] = []

  beforeEach(() => {
    pending.length = 0
    handlersList.length = 0
    signals.length = 0
    streamChatMessage.mockReset()
    streamChatMessage.mockImplementation(
      (
        _conversationId,
        _content,
        _model,
        handlers: StreamHandlersLike,
        signal?: AbortSignal,
      ) => {
        handlersList.push(handlers)
        signals.push(signal)
        const d = deferred()
        pending.push(d)
        return d.promise
      },
    )
  })

  it('keeps an in-flight stream alive after unmount so the reply is persisted', async () => {
    const { result, unmount } = renderHook(() => useChatStreams())
    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    const signal = signals[0]
    expect(signal).toBeDefined()
    expect(signal?.aborted).toBe(false)

    unmount()
    // Leaving the chat page must not abort the request; otherwise the server
    // stops before saving the assistant reply (BR-0009).
    expect(signal?.aborted).toBe(false)

    pending[0].resolve()
    await act(async () => {})
  })

  it('streams two chats concurrently and keeps both states independent', async () => {
    const { result } = renderHook(() => useChatStreams())

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    expect(result.current.get('a').streaming).toBe(true)
    expect(result.current.get('b').streaming).toBe(false)

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'b', content: 'B' }))
    })
    expect(result.current.get('b').streaming).toBe(true)
    expect(streamChatMessage).toHaveBeenCalledTimes(2)

    // A is untouched while B streams.
    expect(result.current.get('a').streaming).toBe(true)

    pending[0].resolve()
    await act(async () => {})
    expect(result.current.get('a').streaming).toBe(false)
    expect(result.current.get('b').streaming).toBe(true)

    pending[1].resolve()
    await act(async () => {})
    expect(result.current.get('b').streaming).toBe(false)
  })

  it('does not abort or lose A state when B is read or when returning to A', async () => {
    vi.useFakeTimers()
    try {
      const { result } = renderHook(() => useChatStreams())

      await act(async () => {
        void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
      })
      act(() => {
        handlersList[0]?.onDelta?.('hel')
        handlersList[0]?.onDelta?.('lo')
      })
      act(() => {
        vi.advanceTimersByTime(60)
      })
      expect(result.current.get('a').streaming).toBe(true)
      expect(result.current.get('a').text).toBe('hello')

      // Reading B (an "unrelated switch") never touches A's state object.
      const aStateBefore = result.current.get('a')
      expect(result.current.get('b').streaming).toBe(false)
      expect(result.current.get('a')).toBe(aStateBefore)
      expect(result.current.get('a').streaming).toBe(true)
      expect(result.current.get('a').text).toBe('hello')
    } finally {
      vi.useRealTimers()
    }
  })

  it('stop only affects the targeted chat', async () => {
    const { result } = renderHook(() => useChatStreams())

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ conversationId: 'b', content: 'B' }))
    })
    expect(result.current.get('a').streaming).toBe(true)
    expect(result.current.get('b').streaming).toBe(true)

    act(() => {
      result.current.stop('a')
    })
    expect(result.current.get('a').streaming).toBe(false)
    expect(result.current.get('b').streaming).toBe(true)
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
  })

  it('reset only affects the targeted chat', async () => {
    const { result } = renderHook(() => useChatStreams())

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ conversationId: 'b', content: 'B' }))
    })
    expect(result.current.get('a').streaming).toBe(true)
    expect(result.current.get('b').streaming).toBe(true)

    act(() => {
      result.current.reset('a')
    })
    expect(result.current.get('a').streaming).toBe(false)
    expect(result.current.get('a').queue).toHaveLength(0)
    expect(result.current.get('b').streaming).toBe(true)

    pending[1].resolve()
    await act(async () => {})
    expect(streamChatMessage).toHaveBeenCalledTimes(2)
  })

  it('cancelQueueItem only affects the targeted chat', async () => {
    const { result } = renderHook(() => useChatStreams())

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    act(() => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A2' }))
    })
    act(() => {
      void result.current.send(makeInput({ conversationId: 'b', content: 'B' }))
    })
    act(() => {
      void result.current.send(makeInput({ conversationId: 'b', content: 'B2' }))
    })
    expect(result.current.get('a').queue.map((item) => item.content)).toEqual(['A2'])
    expect(result.current.get('b').queue.map((item) => item.content)).toEqual(['B2'])

    const bItem = result.current.get('b').queue[0]
    if (!bItem) {
      throw new Error('expected a queued item for b')
    }
    act(() => {
      result.current.cancelQueueItem('b', bItem.id)
    })
    // A's queue is untouched.
    expect(result.current.get('a').queue.map((item) => item.content)).toEqual(['A2'])
    expect(result.current.get('b').queue).toHaveLength(0)
  })
})