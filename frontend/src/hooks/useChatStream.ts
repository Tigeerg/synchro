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

export interface ChatStreamState {
  streaming: boolean
  text: string
  tool: StreamToolEvent | null
  optimisticUser: Message | null
  error: string | null
  errorCode: string | null
  stopped: boolean
  send: (input: SendMessageInput) => Promise<void>
  stop: () => void
  reset: () => void
}

interface InternalState {
  streaming: boolean
  text: string
  tool: StreamToolEvent | null
  optimisticUser: Message | null
  error: string | null
  errorCode: string | null
  stopped: boolean
}

const INITIAL_STATE: InternalState = {
  streaming: false,
  text: '',
  tool: null,
  optimisticUser: null,
  error: null,
  errorCode: null,
  stopped: false,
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

  const cancelFlush = useCallback((): void => {
    if (flushTimerRef.current !== null) {
      window.clearTimeout(flushTimerRef.current)
      flushTimerRef.current = null
    }
  }, [])

  useEffect(() => {
    return () => {
      runIdRef.current += 1
      controllerRef.current?.abort()
      controllerRef.current = null
      cancelFlush()
    }
  }, [cancelFlush])

  const reset = useCallback((): void => {
    runIdRef.current += 1
    controllerRef.current?.abort()
    controllerRef.current = null
    cancelFlush()
    setState(INITIAL_STATE)
  }, [cancelFlush])

  const stop = useCallback((): void => {
    controllerRef.current?.abort()
  }, [])

  const send = useCallback(async (input: SendMessageInput): Promise<void> => {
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

    setState({
      streaming: true,
      text: '',
      tool: null,
      optimisticUser,
      error: null,
      errorCode: null,
      stopped: false,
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
              setState((current) => ({ ...current, tool: event }))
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
        }))
      }
    }
  }, [cancelFlush])

  return { ...state, send, stop, reset }
}
