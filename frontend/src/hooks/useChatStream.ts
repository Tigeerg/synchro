import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { isAbortError, toUserMessage } from '../api/errors'
import { streamChatMessage } from '../api/stream'
import type { Message, StreamToolEvent } from '../api/types'

export interface SendMessageInput {
  conversationId: string
  content: string
  model: string
  sequence: number
  onSettled: () => Promise<void>
}

export interface QueuedMessage {
  id: string
  content: string
  sequence: number
}

/** A confirm-gated tool call waiting for the user's decision in the UI. */
export interface PendingConfirm {
  pendingToolId: string
  skill: string
  summary: string
  arguments: Record<string, unknown> | null
}

/** Per-conversation rendering state. `get()` returns exactly this shape. */
export interface ChatStreamData {
  streaming: boolean
  text: string
  reasoning: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  optimisticUser: Message | null
  /** True once the server acknowledged the user message (meta event). */
  acknowledged: boolean
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
  pendingConfirm: PendingConfirm | null
}

export interface ChatStreamState extends ChatStreamData {
  send: (input: SendMessageInput) => Promise<void>
  stop: () => void
  reset: () => void
  cancelQueueItem: (id: string) => void
}

/**
 * Streaming state kept per conversation so that switching the active chat never
 * aborts a stream running in another chat. Several chats can stream at once.
 */
export interface ChatStreamsApi {
  get: (conversationId: string | null | undefined) => ChatStreamData
  send: (input: SendMessageInput) => Promise<void>
  stop: (conversationId: string | null | undefined) => void
  reset: (conversationId: string | null | undefined) => void
  cancelQueueItem: (conversationId: string | null | undefined, id: string) => void
  clearPendingConfirm: (conversationId: string | null | undefined) => void
}

interface InternalState {
  streaming: boolean
  text: string
  reasoning: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  optimisticUser: Message | null
  acknowledged: boolean
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
  pendingConfirm: PendingConfirm | null
}

interface ChatRuntime {
  controller: AbortController | null
  runId: number
  flushTimer: number | null
  queue: QueuedMessage[]
  enqueuedGap: number
  streaming: boolean
  cancelled: boolean
}

const INITIAL_STATE: InternalState = {
  streaming: false,
  text: '',
  reasoning: '',
  tool: null,
  tools: [],
  optimisticUser: null,
  acknowledged: false,
  error: null,
  errorCode: null,
  stopped: false,
  queue: [],
  pendingConfirm: null,
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

const STREAM_RENDER_INTERVAL_MS = 50

function makeQueuedId(): string {
  return `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

/**
 * Manager that tracks a separate, independent stream per conversation. The
 * ChatPage mounts one instance for the whole page, so switching tabs or the
 * active chat leaves any in-flight stream running and preserves its state.
 */
export function useChatStreams(): ChatStreamsApi {
  const [states, setStates] = useState<Record<string, InternalState>>({})
  const runtimesRef = useRef(new Map<string, ChatRuntime>())
  const sendFnRef = useRef<(input: SendMessageInput) => Promise<void>>(async () => {})
  const { current: runtimes } = runtimesRef

  const patchState = useCallback(
    (id: string, updater: (current: InternalState) => InternalState): void => {
      setStates((previous) => {
        const current = (previous[id] ?? INITIAL_STATE) as InternalState
        const next = updater(current)
        if (next === current) {
          return previous
        }
        return { ...previous, [id]: next }
      })
    },
    [],
  )

  const ensureRuntime = useCallback(
    (id: string): ChatRuntime => {
      let runtime = runtimes.get(id)
      if (!runtime) {
        runtime = {
          controller: null,
          runId: 0,
          flushTimer: null,
          queue: [],
          enqueuedGap: 0,
          streaming: false,
          cancelled: true,
        }
        runtimes.set(id, runtime)
      }
      return runtime
    },
    [runtimes],
  )

  const cancelFlush = useCallback((runtime: ChatRuntime): void => {
    if (runtime.flushTimer !== null) {
      window.clearTimeout(runtime.flushTimer)
      runtime.flushTimer = null
    }
  }, [])

  const runSend = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const id = input.conversationId
      const runtime = ensureRuntime(id)
      const runId = runtime.runId + 1
      runtime.runId = runId
      runtime.controller?.abort()
      const controller = new AbortController()
      runtime.controller = controller

      const optimisticUser: Message = {
        id: `pending-${Date.now()}`,
        conversation_id: id,
        sequence: input.sequence,
        role: 'user',
        content: input.content,
        model: input.model || null,
        input_tokens: 0,
        output_tokens: 0,
        cost_rub: 0,
        created_at: new Date().toISOString(),
      }

      runtime.streaming = true
      patchState(id, () => ({
        streaming: true,
        text: '',
        reasoning: '',
        tool: null,
        tools: [],
        optimisticUser,
        acknowledged: false,
        error: null,
        errorCode: null,
        stopped: false,
        queue: runtime.queue,
        pendingConfirm: null,
      }))

      let accumulated = ''
      let completed = false
      let streamError: string | null = null
      let wasStopped = false

      const flushText = (): void => {
        cancelFlush(runtime)
        if (runtime.runId !== runId) {
          return
        }
        patchState(id, (current) =>
          current.text === accumulated ? current : { ...current, text: accumulated },
        )
      }

      const scheduleTextFlush = (): void => {
        if (runtime.flushTimer !== null) {
          return
        }
        runtime.flushTimer = window.setTimeout(() => {
          runtime.flushTimer = null
          if (runtime.runId !== runId) {
            return
          }
          patchState(id, (current) =>
            current.text === accumulated ? current : { ...current, text: accumulated },
          )
        }, STREAM_RENDER_INTERVAL_MS)
      }

      try {
        const result = await streamChatMessage(
          id,
          input.content,
          input.model,
          {
            onMeta: (meta) => {
              if (runtime.runId !== runId) {
                return
              }
              patchState(id, (current) => ({
                ...current,
                acknowledged: true,
                optimisticUser: current.optimisticUser
                  ? {
                      ...current.optimisticUser,
                      id: meta.user_message_id,
                      model: meta.model,
                    }
                  : current.optimisticUser,
              }))
            },
            onDelta: (text) => {
              accumulated += text
              if (runtime.runId === runId) {
                scheduleTextFlush()
              }
            },
            onReasoning: (text) => {
              if (runtime.runId === runId) {
                patchState(id, (current) => ({
                  ...current,
                  reasoning: current.reasoning + text,
                }))
              }
            },
            onTool: (event) => {
              if (runtime.runId === runId) {
                patchState(id, (current) => ({
                  ...current,
                  tools: [...current.tools, event],
                  tool: event,
                  pendingConfirm: event.pendingToolId
                    ? {
                        pendingToolId: event.pendingToolId,
                        skill: event.skill,
                        summary: event.summary ?? '',
                        arguments: event.arguments ?? null,
                      }
                    : current.pendingConfirm,
                }))
              }
            },
            onDone: () => {
              completed = true
              flushText()
            },
            onError: (error) => {
              streamError = error.message
              flushText()
              if (runtime.runId === runId) {
                patchState(id, (current) => ({
                  ...current,
                  error: error.message,
                  errorCode: error.code,
                }))
              }
            },
          },
          controller.signal,
        )
        completed = result.completed
      } catch (caught) {
        if (runtime.runId !== runId) {
          return
        }
        if (isAbortError(caught)) {
          wasStopped = true
          patchState(id, (current) => ({ ...current, stopped: true }))
        } else {
          streamError = toUserMessage(caught)
          patchState(id, (current) => ({ ...current, error: streamError }))
        }
      } finally {
        if (runtime.runId !== runId) {
          if (runtime.controller === controller) {
            runtime.controller = null
          }
          return
        }

        runtime.streaming = false
        patchState(id, (current) => ({
          ...current,
          streaming: false,
          ...(wasStopped ? { stopped: true } : {}),
        }))
        flushText()
        runtime.controller = null

        if (wasStopped) {
          // Give the server a moment to persist the user message before refreshing.
          await wait(350)
        }
        if (runtime.runId !== runId) {
          return
        }

        try {
          await input.onSettled()
        } catch (caught) {
          console.debug('Failed to refresh chat state after streaming.', caught)
        }

        if (runtime.runId === runId) {
          patchState(id, (current) => ({
            ...current,
            optimisticUser: null,
            acknowledged: false,
            text: completed && !streamError ? '' : current.text,
            reasoning: completed && !streamError ? '' : current.reasoning,
            tool: completed && !streamError ? null : current.tool,
            tools: completed && !streamError ? [] : current.tools,
          }))
        }

        if (runtime.cancelled) {
          return
        }

        const next = runtime.queue.shift()
        if (next) {
          patchState(id, (current) => ({ ...current, queue: runtime.queue }))
          await sendFnRef.current({ ...input, content: next.content, sequence: next.sequence })
        }
      }
    },
    [cancelFlush, ensureRuntime, patchState],
  )

  sendFnRef.current = runSend

  const send = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const runtime = ensureRuntime(input.conversationId)
      runtime.cancelled = false
      if (!runtime.streaming && runtime.queue.length === 0) {
        runtime.enqueuedGap = 0
        await sendFnRef.current(input)
        return
      }
      // input.sequence is the next message sequence (lastSequence + 1). Each item
      // placed on the queue takes a strictly increasing sequence: next + 1 + the
      // number already queued in this run, so repeated enqueues never collide.
      const sequence = input.sequence + 1 + runtime.enqueuedGap
      runtime.enqueuedGap += 1
      const item: QueuedMessage = {
        id: makeQueuedId(),
        content: input.content,
        sequence,
      }
      runtime.queue = [...runtime.queue, item]
      patchState(input.conversationId, (current) => ({ ...current, queue: runtime.queue }))
    },
    [ensureRuntime, patchState],
  )

  const stop = useCallback(
    (conversationId: string | null | undefined): void => {
      if (!conversationId) {
        return
      }
      const runtime = runtimes.get(conversationId)
      if (!runtime) {
        return
      }
      runtime.cancelled = true
      runtime.queue = []
      runtime.enqueuedGap = 0
      runtime.streaming = false
      runtime.controller?.abort()
      patchState(conversationId, (current) => ({ ...current, queue: [], streaming: false }))
    },
    [patchState, runtimes],
  )

  const reset = useCallback(
    (conversationId: string | null | undefined): void => {
      if (!conversationId) {
        return
      }
      const runtime = ensureRuntime(conversationId)
      runtime.runId += 1
      runtime.cancelled = true
      runtime.controller?.abort()
      runtime.controller = null
      cancelFlush(runtime)
      runtime.queue = []
      runtime.enqueuedGap = 0
      runtime.streaming = false
      patchState(conversationId, () => INITIAL_STATE)
    },
    [cancelFlush, ensureRuntime, patchState],
  )

  const cancelQueueItem = useCallback(
    (conversationId: string | null | undefined, id: string): void => {
      if (!conversationId) {
        return
      }
      const runtime = runtimes.get(conversationId)
      if (!runtime) {
        return
      }
      const next = runtime.queue.filter((item) => item.id !== id)
      if (next.length === runtime.queue.length) {
        return
      }
      runtime.queue = next
      patchState(conversationId, (current) => ({ ...current, queue: next }))
    },
    [patchState, runtimes],
  )

  const get = useCallback(
    (conversationId: string | null | undefined): ChatStreamData => {
      return conversationId ? (states[conversationId] ?? INITIAL_STATE) : INITIAL_STATE
    },
    [states],
  )

  const clearPendingConfirm = useCallback(
    (conversationId: string | null | undefined): void => {
      if (!conversationId) {
        return
      }
      patchState(conversationId, (current) => ({ ...current, pendingConfirm: null }))
    },
    [patchState],
  )

  // When the chat page unmounts (navigating to other sections), do NOT abort an
  // in-flight stream: closing the SSE connection makes the server stop and skip
  // persisting the assistant reply (BR-2026-0009 — the answer was lost after
  // leaving the chat). Letting the request finish means the server saves the
  // full reply, so returning to the chat shows it. The user message is persisted
  // regardless. Explicit "stop" and logout still abort via `stop()`/`reset()`.
  useEffect(() => {
    const live = runtimes
    return () => {
      for (const runtime of live.values()) {
        cancelFlush(runtime)
      }
      live.clear()
    }
  }, [cancelFlush, runtimes])

  return useMemo(
    () => ({ get, send, stop, reset, cancelQueueItem, clearPendingConfirm }),
    [cancelQueueItem, clearPendingConfirm, get, reset, send, stop],
  )
}

/**
 * Single-chat adapter used by callers that stream just one conversation at a
 * time. It binds to the conversationId of the most recent `send()` and keeps
 * that chat's state rendered even across unrelated re-renders.
 */
export function useChatStream(): ChatStreamState {
  const streams = useChatStreams()
  const [activeId, setActiveId] = useState<string | null>(null)
  const activeIdRef = useRef<string | null>(null)
  activeIdRef.current = activeId

  const data = streams.get(activeId)

  const send = useCallback(
    (input: SendMessageInput): Promise<void> => {
      activeIdRef.current = input.conversationId
      setActiveId(input.conversationId)
      return streams.send(input)
    },
    [streams],
  )
  const stop = useCallback((): void => {
    streams.stop(activeIdRef.current)
  }, [streams])
  const reset = useCallback((): void => {
    streams.reset(activeIdRef.current)
  }, [streams])
  const cancelQueueItem = useCallback(
    (id: string): void => {
      streams.cancelQueueItem(activeIdRef.current, id)
    },
    [streams],
  )

  return { ...data, send, stop, reset, cancelQueueItem }
}