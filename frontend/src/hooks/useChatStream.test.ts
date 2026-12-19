// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/errors'
import { useChatStream, useChatStreams, type SendMessageInput } from './useChatStream'

const { streamChatMessage } = vi.hoisted(() => ({ streamChatMessage: vi.fn() }))
const { agentRunsApi, streamAgentRun } = vi.hoisted(() => ({
  agentRunsApi: {
    config: vi.fn(),
    enqueueTurn: vi.fn(),
    listTurns: vi.fn(),
    cancelTurn: vi.fn(),
    cancelRun: vi.fn(),
    getRun: vi.fn(),
    events: vi.fn(),
    activeRun: vi.fn(),
  },
  streamAgentRun: vi.fn(),
}))

vi.mock('../api/stream', () => ({ streamChatMessage }))
vi.mock('../api/endpoints', () => ({ agentRunsApi, streamAgentRun }))

beforeEach(() => {
  agentRunsApi.config.mockReset()
  agentRunsApi.enqueueTurn.mockReset()
  agentRunsApi.listTurns.mockReset()
  agentRunsApi.cancelTurn.mockReset()
  agentRunsApi.cancelRun.mockReset()
  agentRunsApi.getRun.mockReset()
  agentRunsApi.events.mockReset()
  agentRunsApi.activeRun.mockReset()
  // Default: no active run server-side (idle chat).
  agentRunsApi.activeRun.mockResolvedValue({
    run_id: null,
    queue_item_id: null,
    status: null,
    last_seq: 0,
  })
  streamAgentRun.mockReset()
  // Default: the durable queue is off, so every test keeps the interactive path.
  agentRunsApi.config.mockResolvedValue({ queue_enabled: false, journal_enabled: false })
})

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
  onReplace?: (text: string) => void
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

  it('replaces accumulated text when a replace event arrives', async () => {
    const { result } = renderHook(() => useChatStreams())

    await act(async () => {
      void result.current.send(makeInput({ conversationId: 'a', content: 'A' }))
    })
    act(() => {
      handlersList[0]?.onDelta?.('old ')
      handlersList[0]?.onDelta?.('answer')
      handlersList[0]?.onReplace?.('fixed answer')
    })
    expect(result.current.get('a').text).toBe('fixed answer')
    pending[0].resolve()
    await act(async () => {})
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

describe('useChatStreams durable run queue (Stage 3.2)', () => {
  const pending: Deferred[] = []

  beforeEach(() => {
    pending.length = 0
    window.localStorage.clear()
    streamChatMessage.mockReset()
    streamChatMessage.mockImplementation(() => {
      const d = deferred()
      pending.push(d)
      return d.promise
    })
  })

  async function flushConfig(): Promise<void> {
    await act(async () => {})
    await act(async () => {})
  }

  function enabled(): void {
    agentRunsApi.config.mockResolvedValue({ queue_enabled: true, journal_enabled: true })
  }

  it('sends through the durable queue and follows the run stream to completion', async () => {
    enabled()
    agentRunsApi.enqueueTurn.mockResolvedValue({
      queue_item_id: 'item-1',
      run_id: 'run-1',
      status: 'queued',
      queue_position: 1,
    })
    streamAgentRun.mockImplementation(
      async (_runId: string, _after: number, handlers: { onEvent?: (event: unknown) => void }) => {
        handlers.onEvent?.({
          seq: 1,
          type: 'tool',
          payload: { phase: 'start', skill: 'web_search', status: 'running' },
          created_at: 'now',
        })
        handlers.onEvent?.({
          seq: 2,
          type: 'done',
          payload: { status: 'done' },
          created_at: 'now',
        })
      },
    )
    const onSettled = vi.fn().mockResolvedValue(undefined)

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void result.current.send(makeInput({ content: 'hi', onSettled }))
    })

    expect(streamChatMessage).not.toHaveBeenCalled()
    expect(agentRunsApi.enqueueTurn).toHaveBeenCalledTimes(1)
    const [chatId, payload, key] = agentRunsApi.enqueueTurn.mock.calls[0] as [
      string,
      { content: string },
      string,
    ]
    expect(chatId).toBe('c1')
    expect(payload.content).toBe('hi')
    expect(typeof key).toBe('string')
    expect(key.length).toBeGreaterThan(0)

    const state = result.current.get('c1')
    expect(state.streaming).toBe(false)
    expect(state.optimisticUser).toBeNull()
    expect(onSettled).toHaveBeenCalledTimes(1)
  })

  it('sends the attachment ids with the durable turn', async () => {
    enabled()
    agentRunsApi.enqueueTurn.mockResolvedValue({
      queue_item_id: 'item-a',
      run_id: null,
      status: 'queued',
      queue_position: 1,
    })
    streamAgentRun.mockImplementation(
      async (_runId: string, _after: number, handlers: { onEvent?: (event: unknown) => void }) => {
        handlers.onEvent?.({
          seq: 1,
          type: 'done',
          payload: { status: 'done' },
          created_at: 'now',
        })
      },
    )

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void result.current.send(makeInput({ content: 'см. файл', attachmentIds: ['att-1', 'att-2'] }))
    })

    expect(agentRunsApi.enqueueTurn).toHaveBeenCalledTimes(1)
    const [, payload] = agentRunsApi.enqueueTurn.mock.calls[0] as [
      string,
      { content: string; attachment_ids?: string[] },
      string,
    ]
    expect(payload.attachment_ids).toEqual(['att-1', 'att-2'])
  })

  it('ignores events whose seq was already applied (dedupe)', async () => {
    enabled()
    agentRunsApi.enqueueTurn.mockResolvedValue({
      queue_item_id: 'item-2',
      run_id: 'run-2',
      status: 'queued',
      queue_position: 1,
    })
    let releaseStream: () => void = () => {}
    const streamDone = new Promise<void>((resolve) => {
      releaseStream = resolve
    })
    streamAgentRun.mockImplementation(
      (_runId: string, _after: number, handlers: { onEvent?: (event: unknown) => void }) => {
        const toolStart = {
          seq: 1,
          type: 'tool',
          payload: { phase: 'start', skill: 'web_search', status: 'running' },
          created_at: 'now',
        }
        handlers.onEvent?.(toolStart)
        handlers.onEvent?.(toolStart) // stale duplicate: must be ignored
        handlers.onEvent?.({
          seq: 2,
          type: 'tool',
          payload: { phase: 'done', skill: 'web_search', status: 'ok', summary: 'ok' },
          created_at: 'now',
        })
        return streamDone
      },
    )

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void result.current.send(makeInput({ content: 'hi' }))
    })

    // Two distinct events applied; the duplicate seq 1 did not add a third step.
    expect(result.current.get('c1').tools).toHaveLength(2)

    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-2',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 2,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    releaseStream()
    await act(async () => {})
    expect(result.current.get('c1').streaming).toBe(false)
  })

  it('falls back to the interactive stream when the queue is off (404)', async () => {
    enabled()
    agentRunsApi.enqueueTurn.mockRejectedValue(new ApiError('durable turns are disabled', 404))

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void result.current.send(makeInput({ content: 'hi' }))
    })

    expect(streamChatMessage).toHaveBeenCalledTimes(1)
    expect(streamChatMessage.mock.calls[0]?.[1]).toBe('hi')
    expect(result.current.get('c1').streaming).toBe(true)

    pending[0]?.resolve()
    await act(async () => {})
    expect(result.current.get('c1').streaming).toBe(false)
  })

  it('persists the active run id per chat so a reload can resume it', async () => {
    enabled()
    agentRunsApi.enqueueTurn.mockResolvedValue({
      queue_item_id: 'item-3',
      run_id: 'run-3',
      status: 'queued',
      queue_position: 1,
    })
    let releaseStream: () => void = () => {}
    const streamDone = new Promise<void>((resolve) => {
      releaseStream = resolve
    })
    streamAgentRun.mockImplementation(() => streamDone)

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void result.current.send(makeInput({ content: 'hi' }))
    })

    const raw = window.localStorage.getItem('synchro.agentRun:c1:u1')
    expect(raw).not.toBeNull()
    expect(raw).toContain('run-3')

    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-3',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 0,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    releaseStream()
    await act(async () => {})
    // A finished run drops its saved record.
    expect(window.localStorage.getItem('synchro.agentRun:c1:u1')).toBeNull()
    void result
  })

  it('discovers an active run for a second client with empty localStorage', async () => {
    enabled()
    // A different device/browser: nothing saved locally, but the server reports
    // an in-flight run for this chat.
    expect(window.localStorage.getItem('synchro.agentRun:c1:u1')).toBeNull()
    agentRunsApi.activeRun.mockResolvedValue({
      run_id: 'run-remote',
      queue_item_id: null,
      status: 'running',
      last_seq: 4,
    })
    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-remote',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 4,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    streamAgentRun.mockImplementation(async () => {})

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    const onSettled = vi.fn().mockResolvedValue(undefined)
    await act(async () => {
      result.current.resume('c1', { onSettled })
    })
    await act(async () => {})

    // The server active-run probe ran even though localStorage was empty, and
    // the hook subscribed to the discovered run from the server cursor.
    expect(agentRunsApi.activeRun).toHaveBeenCalledWith('c1')
    expect(streamAgentRun).toHaveBeenCalledTimes(1)
    expect(streamAgentRun.mock.calls[0]?.[0]).toBe('run-remote')
    expect(streamAgentRun.mock.calls[0]?.[1]).toBe(4)
    expect(onSettled).toHaveBeenCalledTimes(1)
    expect(result.current.get('c1').streaming).toBe(false)
  })

  it('shows the waiting status and polls a queued turn until its run appears', async () => {
    vi.useFakeTimers()
    try {
      enabled()
      // First probe: queued with no run yet; second: the run is ready.
      agentRunsApi.activeRun
        .mockResolvedValueOnce({
          run_id: null,
          queue_item_id: 'item-q',
          status: 'queued',
          last_seq: 0,
        })
        .mockResolvedValueOnce({
          run_id: 'run-q',
          queue_item_id: null,
          status: 'running',
          last_seq: 0,
        })
      agentRunsApi.getRun.mockResolvedValue({
        id: 'run-q',
        conversation_id: 'c1',
        status: 'done',
        model: 'mock',
        last_seq: 0,
        input_tokens: 0,
        output_tokens: 0,
        cost_rub: 0,
        partial_text: null,
        error: null,
        created_at: 'now',
        started_at: 'now',
        finished_at: 'now',
      })
      streamAgentRun.mockImplementation(async () => {})

      const { result } = renderHook(() => useChatStreams('u1'))
      // Config is cached; the first resume probe reports the queued item.
      await act(async () => {})
      const onSettled = vi.fn().mockResolvedValue(undefined)
      await act(async () => {
        result.current.resume('c1', { onSettled })
      })
      // The probe resolved into the waiting state.
      expect(result.current.get('c1').streaming).toBe(true)
      expect(result.current.get('c1').runStage).toBe('queued')

      // Advance one poll interval: the run id now appears and the hook follows it.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000)
      })
      await act(async () => {})

      expect(agentRunsApi.activeRun.mock.calls.length).toBeGreaterThanOrEqual(2)
      expect(streamAgentRun).toHaveBeenCalledTimes(1)
      expect(streamAgentRun.mock.calls[0]?.[0]).toBe('run-q')
      expect(onSettled).toHaveBeenCalledTimes(1)
      expect(result.current.get('c1').streaming).toBe(false)
      expect(result.current.get('c1').runStage).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not probe active-run when the durable queue is disabled', async () => {
    // Config stays at the default (queue disabled).
    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    const onSettled = vi.fn().mockResolvedValue(undefined)
    await act(async () => {
      result.current.resume('c1', { onSettled })
    })
    await act(async () => {})

    expect(agentRunsApi.activeRun).not.toHaveBeenCalled()
    expect(streamAgentRun).not.toHaveBeenCalled()
    expect(onSettled).not.toHaveBeenCalled()
    expect(result.current.get('c1').streaming).toBe(false)
  })

  it('resumes a saved run from its last seq on chat open', async () => {
    enabled()
    window.localStorage.setItem(
      'synchro.agentRun:c1:u1',
      JSON.stringify({ runId: 'run-9', seq: 7, key: 'key-9' }),
    )
    // Server confirms the same run is active: the local cursor (seq 7) wins.
    agentRunsApi.activeRun.mockResolvedValue({
      run_id: 'run-9',
      queue_item_id: null,
      status: 'running',
      last_seq: 9,
    })
    streamAgentRun.mockImplementation(async () => {})
    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-9',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 7,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    const onSettled = vi.fn().mockResolvedValue(undefined)
    await act(async () => {
      result.current.resume('c1', { onSettled })
    })
    await act(async () => {})

    expect(agentRunsApi.activeRun).toHaveBeenCalledWith('c1')
    expect(streamAgentRun).toHaveBeenCalledTimes(1)
    expect(streamAgentRun.mock.calls[0]?.[0]).toBe('run-9')
    expect(streamAgentRun.mock.calls[0]?.[1]).toBe(7)
    expect(onSettled).toHaveBeenCalledTimes(1)
    expect(agentRunsApi.getRun).toHaveBeenCalledWith('run-9')
    expect(result.current.get('c1').streaming).toBe(false)
  })

  it('reuses the persisted send key after a lost response so no duplicate task is created', async () => {
    enabled()
    // First POST: the server accepted the turn, but the response never arrived.
    agentRunsApi.enqueueTurn
      .mockRejectedValueOnce(new ApiError('network error', 0, 'network'))
      .mockResolvedValueOnce({
        queue_item_id: 'item-lost',
        run_id: 'run-lost',
        status: 'queued',
        queue_position: 1,
      })
    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-lost',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 0,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    streamAgentRun.mockImplementation(async () => {})

    const first = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void first.result.current.send(makeInput({ content: 'hi' }))
    })

    // The key is persisted before the POST and survives the lost response.
    const stored = window.localStorage.getItem('synchro.sendKey:c1:u1')
    expect(stored).not.toBeNull()
    const firstKey = (JSON.parse(stored as string) as { key: string }).key
    expect(agentRunsApi.enqueueTurn).toHaveBeenCalledTimes(1)
    expect(agentRunsApi.enqueueTurn.mock.calls[0]?.[2]).toBe(firstKey)

    // Simulate a reload: a fresh hook instance reads the same storage.
    first.unmount()
    const second = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void second.result.current.send(makeInput({ content: 'hi' }))
    })

    // The retry reuses the SAME key (same server task, no second key).
    expect(agentRunsApi.enqueueTurn).toHaveBeenCalledTimes(2)
    expect(agentRunsApi.enqueueTurn.mock.calls[1]?.[2]).toBe(firstKey)
    const keys = agentRunsApi.enqueueTurn.mock.calls.map((call) => call[2])
    expect(new Set(keys).size).toBe(1)
    // Accepted and confirmed: the key is cleaned up.
    expect(window.localStorage.getItem('synchro.sendKey:c1:u1')).toBeNull()
    await act(async () => {})
  })

  it('does not reuse the send key when the attachment set changes', async () => {
    enabled()
    agentRunsApi.enqueueTurn
      .mockRejectedValueOnce(new ApiError('network error', 0, 'network'))
      .mockResolvedValueOnce({
        queue_item_id: 'item-att',
        run_id: 'run-att',
        status: 'queued',
        queue_position: 1,
      })
    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-att',
      conversation_id: 'c1',
      status: 'done',
      model: 'mock',
      last_seq: 0,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    streamAgentRun.mockImplementation(async () => {})

    const first = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void first.result.current.send(makeInput({ content: 'hi', attachmentIds: ['a-1'] }))
    })
    const stored = window.localStorage.getItem('synchro.sendKey:c1:u1')
    const firstKey = (JSON.parse(stored as string) as { key: string }).key

    // A reload resends the same text but with a different attachment: it is a
    // different task and must get a fresh idempotency key.
    first.unmount()
    const second = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      void second.result.current.send(makeInput({ content: 'hi', attachmentIds: ['a-2'] }))
    })

    expect(agentRunsApi.enqueueTurn).toHaveBeenCalledTimes(2)
    expect(agentRunsApi.enqueueTurn.mock.calls[1]?.[2]).not.toBe(firstKey)
    await act(async () => {})
  })

  it('stop() cancels a restored durable run on the server', async () => {
    enabled()
    // A run was restored from active-run: run_id is known, queue_item_id is null.
    agentRunsApi.activeRun.mockResolvedValue({
      run_id: 'run-remote',
      queue_item_id: null,
      status: 'running',
      last_seq: 0,
    })
    agentRunsApi.cancelRun.mockResolvedValue({
      run_id: 'run-remote',
      status: 'cancelled',
      cancelled: true,
    })
    agentRunsApi.getRun.mockResolvedValue({
      id: 'run-remote',
      conversation_id: 'c1',
      status: 'cancelled',
      model: 'mock',
      last_seq: 0,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    streamAgentRun.mockImplementation(
      (_runId: string, _after: number, _handlers: unknown, signal: AbortSignal) =>
        new Promise<void>((_resolve, reject) => {
          signal.addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          )
        }),
    )

    const { result } = renderHook(() => useChatStreams('u1'))
    await flushConfig()
    await act(async () => {
      result.current.resume('c1', { onSettled: async () => {} })
    })
    await act(async () => {})
    expect(result.current.get('c1').streaming).toBe(true)

    act(() => {
      result.current.stop('c1')
    })
    await act(async () => {})

    // The restored run is cancelled server-side (aborting the client stream alone
    // would leave the run executing) and the local stream status is cleared.
    expect(agentRunsApi.cancelRun).toHaveBeenCalledWith('run-remote')
    expect(result.current.get('c1').streaming).toBe(false)
    expect(window.localStorage.getItem('synchro.agentRun:c1:u1')).toBeNull()
  })
})