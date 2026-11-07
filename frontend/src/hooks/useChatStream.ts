import { useCallback, useEffect, useRef, useState } from 'react'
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

export interface ChatStreamState {
  streaming: boolean
  text: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  optimisticUser: Message | null
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
  send: (input: SendMessageInput) => Promise<void>
  stop: () => void
  reset: () => void
  cancelQueueItem: (id: string) => void
}

interface InternalState {
  streaming: boolean
  text: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  optimisticUser: Message | null
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
}

const INITIAL_STATE: InternalState = {
  streaming: false,
  text: '',
  tool: null,
  tools: [],
  optimisticUser: null,
  error: null,
  errorCode: null,
  stopped: false,
  queue: [],
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

const STREAM_RENDER_INTERVAL_MS = 50

export function useChatStream(): ChatStreamState {
  const [state, setState] = useState<InternalState>(INITIAL_STATE)
  const controllerRef = useRef<AbortController | null>(null)
  const runIdRef = useRef(0)
  const flushTimerRef = useRef<number | null>(null)
  const queueRef = useRef<QueuedMessage[]>([])
  const enqueuedGapRef = useRef(0)
  const streamingRef = useRef(false)
  const cancelledRef = useRef(true)
  const sendRef = useRef<(input: SendMessageInput) => Promise<void>>(async () => {})

  const cancelFlush = useCallback((): void => {
    if (flushTimerRef.current !== null) {
      window.clearTimeout(flushTimerRef.current)
      flushTimerRef.current = null
    }
  }, [])

  useEffect(() => {
    return () => {
      runIdRef.current += 1
      cancelledRef.current = true
      controllerRef.current?.abort()
      controllerRef.current = null
      cancelFlush()
    }
  }, [cancelFlush])

  const enqueue = useCallback((input: SendMessageInput): QueuedMessage => {
    // input.sequence is the next message sequence (lastSequence + 1). Each item
    // placed on the queue takes a strictly increasing sequence: next + 1 + the
    // number already queued in this run, so repeated enqueues never collide.
    const sequence = input.sequence + 1 + enqueuedGapRef.current
    enqueuedGapRef.current += 1
    const item: QueuedMessage = {
      id: `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      content: input.content,
      sequence,
    }
    queueRef.current = [...queueRef.current, item]
    setState((current) => ({ ...current, queue: queueRef.current }))
    return item
  }, [])

  const cancelQueueItem = useCallback((id: string): void => {
    const next = queueRef.current.filter((item) => item.id !== id)
    if (next.length === queueRef.current.length) {
      return
    }
    queueRef.current = next
    setState((current) => ({ ...current, queue: next }))
  }, [])

  const reset = useCallback((): void => {
    runIdRef.current += 1
    cancelledRef.current = true
    controllerRef.current?.abort()
    controllerRef.current = null
    cancelFlush()
    queueRef.current = []
    enqueuedGapRef.current = 0
    streamingRef.current = false
    setState(INITIAL_STATE)
  }, [cancelFlush])

  const stop = useCallback((): void => {
    cancelledRef.current = true
    queueRef.current = []
    enqueuedGapRef.current = 0
    streamingRef.current = false
    controllerRef.current?.abort()
    setState((current) => ({ ...current, queue: [] }))
  }, [])

  const runSend = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const runId = runIdRef.current + 1
      runIdRef.current = runId
      controllerRef.current?.abort()
      const controller = new AbortController()
      controllerRef.current = controller

      const optimisticUser: Message = {
        id: `pending-${Date.now()}`,
        conversation_id: input.conversationId,
        sequence: input.sequence,
        role: 'user',
        content: input.content,
        model: input.model || null,
        input_tokens: 0,
        output_tokens: 0,
        cost_rub: 0,
        created_at: new Date().toISOString(),
      }

      streamingRef.current = true
      setState({
        streaming: true,
        text: '',
        tool: null,
        tools: [],
        optimisticUser,
        error: null,
        errorCode: null,
        stopped: false,
        queue: queueRef.current,
      })

      let accumulated = ''
      let completed = false
      let streamError: string | null = null
      let wasStopped = false

      const flushText = (): void => {
        cancelFlush()
        if (runIdRef.current !== runId) {
          return
        }
        setState((current) =>
          current.text === accumulated ? current : { ...current, text: accumulated },
        )
      }

      const scheduleTextFlush = (): void => {
        if (flushTimerRef.current !== null) {
          return
        }
        flushTimerRef.current = window.setTimeout(() => {
          flushTimerRef.current = null
          if (runIdRef.current !== runId) {
            return
          }
          setState((current) =>
            current.text === accumulated ? current : { ...current, text: accumulated },
          )
        }, STREAM_RENDER_INTERVAL_MS)
      }

      try {
        const result = await streamChatMessage(
          input.conversationId,
          input.content,
          input.model,
          {
            onMeta: (meta) => {
              if (runIdRef.current !== runId) {
                return
              }
              setState((current) => ({
                ...current,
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
              if (runIdRef.current === runId) {
                scheduleTextFlush()
              }
            },
            onTool: (event) => {
              if (runIdRef.current === runId) {
                setState((current) => ({
                  ...current,
                  tools: [...current.tools, event],
                  tool: event,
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
              if (runIdRef.current === runId) {
                setState((current) => ({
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
        if (runIdRef.current !== runId) {
          return
        }
        if (isAbortError(caught)) {
          wasStopped = true
          setState((current) => ({ ...current, stopped: true }))
        } else {
          streamError = toUserMessage(caught)
          setState((current) => ({ ...current, error: streamError }))
        }
      } finally {
        if (runIdRef.current !== runId) {
          if (controllerRef.current === controller) {
            controllerRef.current = null
          }
          return
        }

        streamingRef.current = false
        setState((current) => ({
          ...current,
          streaming: false,
          ...(wasStopped ? { stopped: true } : {}),
        }))
        flushText()
        controllerRef.current = null

        if (wasStopped) {
          // Give the server a moment to persist the user message before refreshing.
          await wait(350)
        }
        if (runIdRef.current !== runId) {
          return
        }

        try {
          await input.onSettled()
        } catch (caught) {
          console.debug('Failed to refresh chat state after streaming.', caught)
        }

        if (runIdRef.current === runId) {
          setState((current) => ({
            ...current,
            optimisticUser: null,
            text: completed && !streamError ? '' : current.text,
            tool: completed && !streamError ? null : current.tool,
            tools: completed && !streamError ? [] : current.tools,
          }))
        }

        if (cancelledRef.current) {
          return
        }

        const next = queueRef.current.shift()
        if (next) {
          setState((current) => ({ ...current, queue: queueRef.current }))
          await sendRef.current({ ...input, content: next.content, sequence: next.sequence })
        }
      }
    },
    [cancelFlush, enqueue],
  )

  sendRef.current = runSend

  const send = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      cancelledRef.current = false
      if (!streamingRef.current && queueRef.current.length === 0) {
        enqueuedGapRef.current = 0
        await sendRef.current(input)
        return
      }
      enqueue(input)
    },
    [enqueue],
  )

  return { ...state, send, stop, reset, cancelQueueItem }
}