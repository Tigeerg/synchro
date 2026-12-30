import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { agentRunsApi, streamAgentRun } from '../api/endpoints'
import { ApiError, isAbortError, toUserMessage } from '../api/errors'
import { streamChatMessage } from '../api/stream'
import type {
  ActiveRunState,
  AgentRun,
  AgentRunEvent,
  AgentRunsConfig,
  Message,
  MessagePart,
  StreamToolEvent,
} from '../api/types'
import i18n from '../i18n'

export interface SendMessageInput {
  conversationId: string
  content: string
  model: string
  sequence: number
  onSettled: () => Promise<void>
  /** A confirm-gated tool event; the page owns the durable confirmation list. */
  onPendingTool?: (event: StreamToolEvent) => void
  /**
   * Attachment ids to bind to this message. The durable queue binds exactly
   * these (Flow chats and messages with attachments use the durable queue too
   * now, Stage 3).
   */
  attachmentIds?: string[]
  /**
   * When false the message always uses the interactive stream. Kept as an
   * escape hatch; the durable queue handles flow chats and attachments.
   */
  queueEligible?: boolean
}

export interface QueuedMessage {
  id: string
  content: string
  sequence: number
}

/** Per-conversation rendering state. `get()` returns exactly this shape. */
export interface ChatStreamData {
  streaming: boolean
  text: string
  reasoning: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  /** Ordered live parts (text + tool steps), matching the saved message parts. */
  parts: MessagePart[]
  optimisticUser: Message | null
  /** True once the server acknowledged the user message (meta event). */
  acknowledged: boolean
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
  /**
   * Stage 3.2: `queued` while the durable turn is waiting for a worker (a
   * discovered run with no `run_id` yet) — the UI shows a "waiting" status
   * instead of the composing indicator. Null otherwise.
   */
  runStage: 'queued' | null
}

export interface ChatStreamState extends ChatStreamData {
  send: (input: SendMessageInput) => Promise<void>
  stop: () => void
  reset: () => void
  cancelQueueItem: (id: string) => void
}

/** Options for resuming a durable run that outlived the previous page view. */
export interface ResumeRunOptions {
  onSettled: () => Promise<void>
  onPendingTool?: (event: StreamToolEvent) => void
}

/** Options for stopping a chat's stream: `onSettled` re-reads state after a server cancel. */
export interface StopStreamOptions {
  onSettled?: () => Promise<void> | void
}

/**
 * Streaming state kept per conversation so that switching the active chat never
 * aborts a stream running in another chat. Several chats can stream at once.
 */
export interface ChatStreamsApi {
  get: (conversationId: string | null | undefined) => ChatStreamData
  send: (input: SendMessageInput) => Promise<void>
  stop: (conversationId: string | null | undefined, options?: StopStreamOptions) => void
  reset: (conversationId: string | null | undefined) => void
  cancelQueueItem: (conversationId: string | null | undefined, id: string) => void
  /** Resume watching a durable run persisted for this chat (Stage 3.2). */
  resume: (conversationId: string, options: ResumeRunOptions) => void
}

interface InternalState {
  streaming: boolean
  text: string
  reasoning: string
  tool: StreamToolEvent | null
  tools: StreamToolEvent[]
  parts: MessagePart[]
  optimisticUser: Message | null
  acknowledged: boolean
  error: string | null
  errorCode: string | null
  stopped: boolean
  queue: QueuedMessage[]
  runStage: 'queued' | null
}

interface ChatRuntime {
  controller: AbortController | null
  runId: number
  flushTimer: number | null
  queue: QueuedMessage[]
  enqueuedGap: number
  streaming: boolean
  cancelled: boolean
  /** Stage 3.2: the interactive stream is replaced by the durable turn queue. */
  durable: boolean
  /** The durable run currently watched for this chat (null while none). */
  agentRunId: string | null
  /** Last event `seq` already applied for `agentRunId` (dedupe / resume). */
  lastSeq: number
  /** Idempotency key of the in-flight durable send. */
  idempotencyKey: string | null
  /** Durable queue item backing the watched run (used by "stop"). */
  queueItemId: string | null
  /** A `resume()` probe is in flight; guards against double discovery. */
  resuming: boolean
}

function appendLiveText(parts: MessagePart[], text: string): void {
  if (!text) {
    return
  }
  const last = parts[parts.length - 1]
  if (last?.type === 'text') {
    last.text = `${last.text ?? ''}${text}`
  } else {
    parts.push({ type: 'text', text })
  }
}

function appendLiveTool(parts: MessagePart[], event: StreamToolEvent): void {
  parts.push({
    type: 'tool',
    tool_run_id: event.callId ?? null,
    skill: event.skill,
    status: event.status,
    ...(event.summary ? { summary: event.summary } : {}),
    ...(event.detail ? { detail: event.detail } : {}),
    ...(event.action ? { action: event.action } : {}),
  })
}

function appendLiveReasoning(parts: MessagePart[], text: string): void {
  if (!text) {
    return
  }
  const last = parts[parts.length - 1]
  if (last?.type === 'reasoning') {
    last.text = `${last.text ?? ''}${text}`
  } else {
    parts.push({ type: 'reasoning', text })
  }
}

const INITIAL_STATE: InternalState = {
  streaming: false,
  text: '',
  reasoning: '',
  tool: null,
  tools: [],
  parts: [],
  optimisticUser: null,
  acknowledged: false,
  error: null,
  errorCode: null,
  stopped: false,
  queue: [],
  runStage: null,
}

/** Statuses that end a durable run; anything after them is ignored. */
const TERMINAL_RUN_STATUSES: ReadonlySet<string> = new Set([
  'done',
  'failed',
  'cancelled',
  'unknown',
])

/** How often the run state is polled to show `partial_text` progress. */
const RUN_POLL_MS = 1500
/** How long the hook keeps polling after the live stream drops, before giving up. */
const RUN_TERMINAL_WAIT_MS = 60_000
/** How many times to look for the run id while the queue item is still `queued`. */
const RUN_DISCOVER_ATTEMPTS = 40

const ACTIVE_RUN_PREFIX = 'synchro.agentRun'
/** Pending idempotency key of a durable send that has not been confirmed yet. */
const SEND_KEY_PREFIX = 'synchro.sendKey'

interface ActiveRunRecord {
  runId: string | null
  seq: number
  key: string
}

/** A durable send persisted before its `POST .../turns` so a lost response is retried, not duplicated. */
interface PendingSendRecord {
  key: string
  content: string
  model: string
  /** Comma-joined attachment ids so a retry with different files is a new task. */
  attachments: string
}

function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

const STREAM_RENDER_INTERVAL_MS = 50

function makeQueuedId(): string {
  return `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Per-user storage key. A null user (anonymous) maps to null so nothing leaks. */
function activeRunStorageKey(userId: string | null, chatId: string): string | null {
  if (!userId) {
    return null
  }
  return `${ACTIVE_RUN_PREFIX}:${chatId}:${userId}`
}

function readActiveRun(userId: string | null, chatId: string): ActiveRunRecord | null {
  const key = activeRunStorageKey(userId, chatId)
  if (!key) {
    return null
  }
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) {
      return null
    }
    const parsed = JSON.parse(raw) as unknown
    if (!isRecord(parsed)) {
      return null
    }
    const runId = typeof parsed.runId === 'string' ? parsed.runId : null
    const seq = typeof parsed.seq === 'number' && Number.isFinite(parsed.seq) ? parsed.seq : 0
    const recordKey = typeof parsed.key === 'string' ? parsed.key : ''
    if (!runId && !recordKey) {
      return null
    }
    return { runId, seq, key: recordKey }
  } catch {
    // Private mode or a disabled storage must not break streaming.
    return null
  }
}

function writeActiveRun(userId: string | null, chatId: string, record: ActiveRunRecord): void {
  const key = activeRunStorageKey(userId, chatId)
  if (!key) {
    return
  }
  try {
    window.localStorage.setItem(key, JSON.stringify(record))
  } catch {
    // Private mode or a disabled storage must not break streaming.
  }
}

function clearActiveRun(userId: string | null, chatId: string): void {
  const key = activeRunStorageKey(userId, chatId)
  if (!key) {
    return
  }
  try {
    window.localStorage.removeItem(key)
  } catch {
    // Private mode or a disabled storage must not break streaming.
  }
}

/** Per-user storage key for the in-flight durable send. A null user maps to null. */
function pendingSendStorageKey(userId: string | null, chatId: string): string | null {
  if (!userId) {
    return null
  }
  return `${SEND_KEY_PREFIX}:${chatId}:${userId}`
}

function readPendingSend(userId: string | null, chatId: string): PendingSendRecord | null {
  const key = pendingSendStorageKey(userId, chatId)
  if (!key) {
    return null
  }
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) {
      return null
    }
    const parsed = JSON.parse(raw) as unknown
    if (!isRecord(parsed)) {
      return null
    }
    const sendKey = typeof parsed.key === 'string' ? parsed.key : ''
    if (!sendKey) {
      return null
    }
    return {
      key: sendKey,
      content: typeof parsed.content === 'string' ? parsed.content : '',
      model: typeof parsed.model === 'string' ? parsed.model : '',
      attachments: typeof parsed.attachments === 'string' ? parsed.attachments : '',
    }
  } catch {
    // Private mode or a disabled storage must not break streaming.
    return null
  }
}

function writePendingSend(userId: string | null, chatId: string, record: PendingSendRecord): void {
  const key = pendingSendStorageKey(userId, chatId)
  if (!key) {
    return
  }
  try {
    window.localStorage.setItem(key, JSON.stringify(record))
  } catch {
    // Private mode or a disabled storage must not break streaming.
  }
}

function clearPendingSend(userId: string | null, chatId: string): void {
  const key = pendingSendStorageKey(userId, chatId)
  if (!key) {
    return
  }
  try {
    window.localStorage.removeItem(key)
  } catch {
    // Private mode or a disabled storage must not break streaming.
  }
}

/** One idempotency key per user send; a repeated POST with it never duplicates. */
function makeIdempotencyKey(): string {
  const cryptoApi = globalThis.crypto
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') {
    return cryptoApi.randomUUID()
  }
  return `run-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

/** A 404 (feature off) or 422/405 (unsupported input) means: use the plain stream. */
function isQueueUnsupported(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.status === 404 || error.status === 422 || error.status === 405)
  )
}

/** Map a durable `tool` run event's payload to the shared stream tool shape. */
function mapRunToolEvent(payload: Record<string, unknown>): StreamToolEvent | null {
  const skill = typeof payload.skill === 'string' ? payload.skill : null
  const phase = payload.phase
  const status = payload.status
  if (!skill || (phase !== 'start' && phase !== 'done')) {
    return null
  }
  if (status !== 'running' && status !== 'ok' && status !== 'error' && status !== 'pending') {
    return null
  }
  const summary = typeof payload.summary === 'string' ? payload.summary : null
  const detail = typeof payload.detail === 'string' ? payload.detail : null
  const action = typeof payload.action === 'string' ? payload.action : null
  const callId = typeof payload.call_id === 'string' ? payload.call_id : null
  const pendingToolId = typeof payload.pending_tool_id === 'string' ? payload.pending_tool_id : null
  const rawArguments = payload.arguments
  return {
    phase,
    skill,
    status,
    ...(callId ? { callId } : {}),
    ...(summary ? { summary } : {}),
    ...(detail ? { detail } : {}),
    ...(action ? { action } : {}),
    ...(pendingToolId ? { pendingToolId } : {}),
    ...(isRecord(rawArguments) ? { arguments: rawArguments } : {}),
  }
}

/**
 * Manager that tracks a separate, independent stream per conversation. The
 * ChatPage mounts one instance for the whole page, so switching tabs or the
 * active chat leaves any in-flight stream running and preserves its state.
 *
 * Stage 3.2: when the durable turn queue is enabled the send goes to
 * `POST /conversations/{id}/turns` and the hook follows the run's ordered events
 * (with the DB as the source of truth) instead of a request-bound SSE stream.
 * `resume()` continues a run saved under `userId` after a reload or chat switch.
 */
export function useChatStreams(userId: string | null = null): ChatStreamsApi {
  const [states, setStates] = useState<Record<string, InternalState>>({})
  const runtimesRef = useRef(new Map<string, ChatRuntime>())
  const sendFnRef = useRef<(input: SendMessageInput) => Promise<void>>(async () => {})
  const configRef = useRef<{
    value: AgentRunsConfig | null
    promise: Promise<AgentRunsConfig> | null
  }>({ value: null, promise: null })
  const userIdRef = useRef(userId)
  userIdRef.current = userId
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
          durable: false,
          agentRunId: null,
          lastSeq: 0,
          idempotencyKey: null,
          queueItemId: null,
          resuming: false,
        }
        runtimes.set(id, runtime)
      }
      return runtime
    },
    [runtimes],
  )

  /** Load `GET /agent-runs/config` once; a failure keeps the interactive stream. */
  const resolveConfig = useCallback(async (): Promise<AgentRunsConfig> => {
    if (configRef.current.value) {
      return configRef.current.value
    }
    if (!configRef.current.promise) {
      configRef.current.promise = agentRunsApi
        .config()
        .then((config) => {
          configRef.current.value = config
          return config
        })
        .catch(() => ({ queue_enabled: false, journal_enabled: false }))
        .finally(() => {
          configRef.current.promise = null
        })
    }
    return configRef.current.promise
  }, [])

  useEffect(() => {
    void resolveConfig()
  }, [resolveConfig])

  const cancelFlush = useCallback((runtime: ChatRuntime): void => {
    if (runtime.flushTimer !== null) {
      window.clearTimeout(runtime.flushTimer)
      runtime.flushTimer = null
    }
  }, [])

  // --- interactive (legacy) streaming path ------------------------------------

  const runLegacySend = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const id = input.conversationId
      const runtime = ensureRuntime(id)
      const runId = runtime.runId + 1
      runtime.runId = runId
      runtime.durable = false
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
        parts: [],
        optimisticUser,
        acknowledged: false,
        error: null,
        errorCode: null,
        stopped: false,
        queue: runtime.queue,
        runStage: null,
      }))

      let accumulated = ''
      let accumulatedReasoning = ''
      let completed = false
      let streamError: string | null = null
      let wasStopped = false
      const liveParts: MessagePart[] = []

      const flushText = (): void => {
        cancelFlush(runtime)
        if (runtime.runId !== runId) {
          return
        }
        patchState(id, (current) => ({
          ...current,
          text: accumulated,
          reasoning: accumulatedReasoning,
          parts: liveParts.length > 0 ? liveParts.map((part) => ({ ...part })) : current.parts,
        }))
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
          patchState(id, (current) => ({
            ...current,
            text: accumulated,
            reasoning: accumulatedReasoning,
            parts: liveParts.length > 0 ? liveParts.map((part) => ({ ...part })) : current.parts,
          }))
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
              appendLiveText(liveParts, text)
              if (runtime.runId === runId) {
                scheduleTextFlush()
              }
            },
            onReplace: (text) => {
              if (text.startsWith(accumulated)) {
                appendLiveText(liveParts, text.slice(accumulated.length))
              } else {
                const nonTextParts = liveParts.filter((part) => part.type !== 'text')
                liveParts.length = 0
                liveParts.push(...nonTextParts, { type: 'text', text })
              }
              accumulated = text
              if (runtime.runId === runId) {
                flushText()
              }
            },
            onReasoning: (text) => {
              accumulatedReasoning += text
              appendLiveReasoning(liveParts, text)
              if (runtime.runId === runId) {
                scheduleTextFlush()
              }
            },
            onTool: (event) => {
              appendLiveTool(liveParts, event)
              if (runtime.runId === runId) {
                flushText()
                patchState(id, (current) => ({
                  ...current,
                  tools: [...current.tools, event],
                  tool: event,
                  parts: liveParts.map((part) => ({ ...part })),
                }))
                if (event.pendingToolId) {
                  input.onPendingTool?.(event)
                }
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
            parts: completed && !streamError ? [] : current.parts,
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

  // --- durable queue path (Stage 3.2) -----------------------------------------

  /** Poll `GET /conversations/{id}/turns` until the queued item gets a run id. */
  const discoverRunId = useCallback(
    async (
      runtime: ChatRuntime,
      generation: number,
      conversationId: string,
      queueItemId: string,
      signal: AbortSignal,
    ): Promise<string | null> => {
      for (let attempt = 0; attempt < RUN_DISCOVER_ATTEMPTS; attempt += 1) {
        if (runtime.runId !== generation || signal.aborted) {
          return null
        }
        try {
          const items = await agentRunsApi.listTurns(conversationId, signal)
          if (runtime.runId !== generation) {
            return null
          }
          const mine = items.find((item) => item.id === queueItemId)
          if (mine?.run_id) {
            return mine.run_id
          }
          if (mine && (mine.status === 'failed' || mine.status === 'cancelled')) {
            return null
          }
        } catch (caught) {
          if (isAbortError(caught)) {
            return null
          }
        }
        await wait(RUN_POLL_MS)
      }
      return null
    },
    [],
  )

  /**
   * Follow one durable run: the SSE projection for ordered tool/terminal events
   * plus a light poll of `partial_text`/status. The DB is the source of truth, so
   * the terminal state read after the stream wins over any intermediate event.
   */
  const watchRun = useCallback(
    async (params: {
      conversationId: string
      runtime: ChatRuntime
      generation: number
      controller: AbortController
      runId: string
      idempotencyKey: string
      onPendingTool?: (event: StreamToolEvent) => void
      onSettled: () => Promise<void>
    }): Promise<void> => {
      const { conversationId, runtime, generation, controller, runId } = params
      let terminalReached = false
      let completed = false
      let runError: string | null = null
      let wasStopped = false
      let pollTimer: number | null = null
      const runTextPart: MessagePart = { type: 'text', text: '' }
      const runParts: MessagePart[] = []

      const persist = (): void => {
        writeActiveRun(userIdRef.current, conversationId, {
          runId: runtime.agentRunId,
          seq: runtime.lastSeq,
          key: params.idempotencyKey,
        })
      }
      const clearPoll = (): void => {
        if (pollTimer !== null) {
          window.clearInterval(pollTimer)
          pollTimer = null
        }
      }

      const applyRun = (run: AgentRun): void => {
        if (runtime.runId !== generation) {
          return
        }
        // Note: `run.last_seq` is deliberately NOT written to `runtime.lastSeq`
        // here. The poll is only for `partial_text`/status; advancing the stream
        // cursor from it could skip a live tool event the SSE has not delivered
        // yet. The cursor advances only from the ordered stream events.
        // A later partial snapshot never shrinks the shown text.
        if (run.partial_text) {
          const nextText = run.partial_text
          runTextPart.text = nextText
          if (runParts.length === 0 || runParts[0] !== runTextPart) {
            runParts.unshift(runTextPart)
          }
          patchState(conversationId, (current) =>
            current.text === nextText
              ? current
              : {
                  ...current,
                  text: nextText,
                  parts: runParts.map((part) => ({ ...part })),
                },
          )
        }
        if (TERMINAL_RUN_STATUSES.has(run.status)) {
          terminalReached = true
          if (run.status === 'done') {
            completed = true
          } else if (run.status === 'failed' || run.status === 'unknown') {
            runError = (run.error && run.error.trim()) || i18n.t('stream.runFailed')
            patchState(conversationId, (current) => ({ ...current, error: runError }))
          } else if (run.status === 'cancelled') {
            wasStopped = true
          }
          controller.abort()
        }
      }

      const onEvent = (event: AgentRunEvent): void => {
        if (runtime.runId !== generation) {
          return
        }
        // Ignore duplicates / stale replays: seq is monotonic within a run.
        if (event.seq <= runtime.lastSeq) {
          return
        }
        runtime.lastSeq = event.seq
        persist()
        if (event.type === 'tool') {
          const tool = mapRunToolEvent(event.payload)
          if (tool) {
            appendLiveTool(runParts, tool)
            patchState(conversationId, (current) => ({
              ...current,
              tools: [...current.tools, tool],
              tool,
              parts: runParts.map((part) => ({ ...part })),
            }))
            if (tool.pendingToolId) {
              params.onPendingTool?.(tool)
            }
          }
          return
        }
        if (TERMINAL_RUN_STATUSES.has(event.type)) {
          const status =
            typeof event.payload.status === 'string' ? event.payload.status : event.type
          terminalReached = true
          if (status === 'done') {
            completed = true
          } else if (status === 'failed' || status === 'unknown') {
            const payloadError =
              typeof event.payload.error === 'string' && event.payload.error.trim()
                ? event.payload.error
                : null
            runError = payloadError ?? i18n.t('stream.runFailed')
            patchState(conversationId, (current) => ({ ...current, error: runError }))
          } else if (status === 'cancelled') {
            wasStopped = true
          }
          controller.abort()
        }
      }

      // `partial_text` is only exposed on the run resource, so poll it while the
      // live projection carries tool/terminal events.
      pollTimer = window.setInterval(() => {
        if (terminalReached || runtime.runId !== generation) {
          return
        }
        void agentRunsApi
          .getRun(runtime.agentRunId ?? runId)
          .then(applyRun)
          .catch(() => {
            // The stream remains the primary source; a missed poll is harmless.
          })
      }, RUN_POLL_MS)

      try {
        await streamAgentRun(runId, runtime.lastSeq, { onEvent }, controller.signal)
      } catch (caught) {
        if (runtime.runId !== generation) {
          return
        }
        if (isAbortError(caught) && !terminalReached) {
          wasStopped = true
        }
      } finally {
        clearPoll()
      }

      if (runtime.runId !== generation) {
        return
      }

      // The stream ended: read the persisted state once (it overrides events).
      if (!terminalReached && runtime.agentRunId) {
        try {
          applyRun(await agentRunsApi.getRun(runtime.agentRunId))
        } catch {
          // Fall through to the polling loop below.
        }
      }
      if (runtime.runId !== generation) {
        return
      }

      // A dropped connection without a terminal event: keep checking until done.
      const deadline = Date.now() + RUN_TERMINAL_WAIT_MS
      while (
        !terminalReached &&
        !wasStopped &&
        runtime.runId === generation &&
        Date.now() < deadline
      ) {
        await wait(RUN_POLL_MS)
        if (runtime.runId !== generation) {
          return
        }
        try {
          applyRun(await agentRunsApi.getRun(runtime.agentRunId ?? runId))
        } catch {
          // Transient poll failure: keep trying until the deadline.
        }
      }
      if (runtime.runId !== generation) {
        return
      }

      runtime.streaming = false
      runtime.durable = false
      runtime.controller = null
      runtime.agentRunId = null
      runtime.lastSeq = 0
      runtime.idempotencyKey = null
      runtime.queueItemId = null
      clearActiveRun(userIdRef.current, conversationId)
      patchState(conversationId, (current) => ({
        ...current,
        streaming: false,
        ...(wasStopped ? { stopped: true } : {}),
        ...(runError ? { error: runError } : {}),
      }))

      try {
        await params.onSettled()
      } catch (caught) {
        console.debug('Failed to refresh chat state after a durable run.', caught)
      }

      if (runtime.runId === generation) {
        patchState(conversationId, (current) => ({
          ...current,
          optimisticUser: null,
          acknowledged: false,
          text: completed && !runError ? '' : current.text,
          reasoning: completed && !runError ? '' : current.reasoning,
          tool: completed && !runError ? null : current.tool,
          tools: completed && !runError ? [] : current.tools,
          parts: completed && !runError ? [] : current.parts,
        }))
      }
    },
    [patchState],
  )

  const runDurableSend = useCallback(
    async (input: SendMessageInput, runtime: ChatRuntime): Promise<void> => {
      const id = input.conversationId
      const generation = runtime.runId + 1
      runtime.runId = generation
      runtime.controller?.abort()
      const controller = new AbortController()
      runtime.controller = controller
      // Reuse a persisted key when retrying the SAME message so a lost response
      // (network drop, reload) resolves to the same server task, never a dupe.
      const attachmentIds = input.attachmentIds ?? []
      const attachmentsFingerprint = attachmentIds.join(',')
      const pendingSend = readPendingSend(userIdRef.current, id)
      const canReuse =
        pendingSend !== null &&
        pendingSend.content === input.content &&
        pendingSend.model === (input.model || '') &&
        pendingSend.attachments === attachmentsFingerprint
      const idempotencyKey = canReuse && pendingSend ? pendingSend.key : makeIdempotencyKey()
      // Persist BEFORE the POST: if the connection drops after the server
      // accepted it, the key survives and the retry sends the same idempotency key.
      writePendingSend(userIdRef.current, id, {
        key: idempotencyKey,
        content: input.content,
        model: input.model || '',
        attachments: attachmentsFingerprint,
      })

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
      runtime.durable = true
      runtime.agentRunId = null
      runtime.lastSeq = 0
      runtime.idempotencyKey = idempotencyKey
      runtime.queueItemId = null
      patchState(id, () => ({
        streaming: true,
        text: '',
        reasoning: '',
        tool: null,
        tools: [],
        parts: [],
        optimisticUser,
        acknowledged: false,
        error: null,
        errorCode: null,
        stopped: false,
        queue: runtime.queue,
        runStage: null,
      }))

      let accepted
      try {
        accepted = await agentRunsApi.enqueueTurn(
          id,
          {
            content: input.content,
            ...(input.model ? { model: input.model } : {}),
            ...(attachmentIds.length > 0 ? { attachment_ids: attachmentIds } : {}),
          },
          idempotencyKey,
        )
      } catch (caught) {
        if (runtime.runId !== generation) {
          return
        }
        if (isQueueUnsupported(caught)) {
          // The feature is off / the chat is unsupported: transparent rollback.
          clearPendingSend(userIdRef.current, id)
          runtime.durable = false
          runtime.controller = null
          await runLegacySend(input)
          return
        }
        // A definitive client rejection means the server created nothing, so drop
        // the key for a clean retry. A network error or a 5xx is ambiguous (the
        // server may have accepted the turn): keep the key to retry idempotently.
        if (caught instanceof ApiError && caught.status >= 400 && caught.status < 500) {
          clearPendingSend(userIdRef.current, id)
        }
        runtime.streaming = false
        runtime.durable = false
        runtime.controller = null
        const message = toUserMessage(caught)
        patchState(id, (current) => ({
          ...current,
          streaming: false,
          error: message,
          optimisticUser: null,
          acknowledged: false,
        }))
        try {
          await input.onSettled()
        } catch {
          // A refresh failure must not hide the error above.
        }
        return
      }
      if (runtime.runId !== generation) {
        return
      }

      runtime.queueItemId = accepted.queue_item_id
      runtime.agentRunId = accepted.run_id
      // The task is accepted (and its queue/run confirmed): the send key has done
      // its job. The active-run record keeps the key for resume dedupe.
      clearPendingSend(userIdRef.current, id)
      writeActiveRun(userIdRef.current, id, {
        runId: accepted.run_id,
        seq: 0,
        key: idempotencyKey,
      })
      patchState(id, (current) => ({ ...current, acknowledged: true }))

      let runId = accepted.run_id
      if (!runId) {
        runId = await discoverRunId(
          runtime,
          generation,
          id,
          accepted.queue_item_id,
          controller.signal,
        )
      }
      if (runtime.runId !== generation) {
        return
      }
      if (!runId) {
        // The run could not be observed now; the key is kept for a later resume.
        runtime.streaming = false
        runtime.durable = false
        runtime.controller = null
        patchState(id, (current) => ({
          ...current,
          streaming: false,
          error: i18n.t('stream.runFailed'),
        }))
        try {
          await input.onSettled()
        } catch {
          // Ignore; the error message above is already shown.
        }
        return
      }
      runtime.agentRunId = runId
      writeActiveRun(userIdRef.current, id, { runId, seq: runtime.lastSeq, key: idempotencyKey })

      await watchRun({
        conversationId: id,
        runtime,
        generation,
        controller,
        runId,
        idempotencyKey,
        onPendingTool: input.onPendingTool,
        onSettled: input.onSettled,
      })
    },
    [discoverRunId, patchState, runLegacySend, watchRun],
  )

  /** Decide between the durable queue and the interactive stream at send time. */
  const dispatchSend = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const runtime = ensureRuntime(input.conversationId)
      const config = configRef.current.value
      if (Boolean(config?.queue_enabled) && input.queueEligible !== false) {
        return runDurableSend(input, runtime)
      }
      return runLegacySend(input)
    },
    [ensureRuntime, runDurableSend, runLegacySend],
  )

  sendFnRef.current = dispatchSend

  const send = useCallback(
    async (input: SendMessageInput): Promise<void> => {
      const runtime = ensureRuntime(input.conversationId)
      runtime.cancelled = false
      const config = configRef.current.value
      const durable = Boolean(config?.queue_enabled) && input.queueEligible !== false
      if (durable || (!runtime.streaming && runtime.queue.length === 0)) {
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

  /**
   * Resume a durable run for this chat (Stage 3.2). Called on chat open.
   *
   * The server is the source of truth: `GET /conversations/{id}/active-run` is
   * asked even when localStorage is empty, so a second device or browser
   * discovers a turn already running for this chat. When a run is active the
   * hook follows its ordered events from the saved `seq` (or the server's
   * `last_seq` when the run is new to this client); when only a queue item
   * exists the UI shows a waiting status while the queue is polled for the run
   * id; when nothing is active the messages are reloaded so an answer that
   * arrived while away shows up.
   */
  const resume = useCallback(
    (conversationId: string, options: ResumeRunOptions): void => {
      const runtime = ensureRuntime(conversationId)
      if (runtime.streaming || runtime.resuming) {
        return
      }
      runtime.resuming = true
      const startGeneration = runtime.runId

      /** Attach the runtime to a run and follow its events starting after `after`. */
      const watch = async (runId: string, after: number, key: string): Promise<void> => {
        const generation = runtime.runId + 1
        runtime.runId = generation
        runtime.cancelled = false
        runtime.durable = true
        runtime.streaming = true
        runtime.resuming = false
        runtime.agentRunId = runId
        runtime.lastSeq = after
        runtime.idempotencyKey = key
        runtime.queueItemId = null
        const controller = new AbortController()
        runtime.controller = controller
        patchState(conversationId, (current) => ({
          ...INITIAL_STATE,
          streaming: true,
          queue: current.queue,
        }))
        // The run is confirmed active server-side: the pending send (if any) is
        // no longer needed for retries.
        clearPendingSend(userIdRef.current, conversationId)
        writeActiveRun(userIdRef.current, conversationId, { runId, seq: after, key })
        await watchRun({
          conversationId,
          runtime,
          generation,
          controller,
          runId,
          idempotencyKey: key,
          onPendingTool: options.onPendingTool,
          onSettled: options.onSettled,
        })
      }

      /**
       * The turn is queued but has no run id yet: show the waiting status and
       * poll `active-run` until the run appears (then follow it) or the queue
       * empties (then reload the messages).
       */
      const waitQueued = async (queueItemId: string): Promise<void> => {
        const generation = runtime.runId + 1
        runtime.runId = generation
        runtime.cancelled = false
        runtime.durable = true
        runtime.streaming = true
        runtime.resuming = false
        runtime.agentRunId = null
        runtime.lastSeq = 0
        runtime.idempotencyKey = ''
        runtime.queueItemId = queueItemId
        const controller = new AbortController()
        runtime.controller = controller
        patchState(conversationId, (current) => ({
          ...INITIAL_STATE,
          streaming: true,
          runStage: 'queued',
          queue: current.queue,
        }))

        for (let attempt = 0; attempt < RUN_DISCOVER_ATTEMPTS; attempt += 1) {
          await wait(RUN_POLL_MS)
          if (runtime.runId !== generation || controller.signal.aborted) {
            return
          }
          let active: ActiveRunState | null = null
          try {
            active = await agentRunsApi.activeRun(conversationId, controller.signal)
          } catch (caught) {
            if (isAbortError(caught)) {
              return
            }
            continue
          }
          if (runtime.runId !== generation) {
            return
          }
          if (active?.run_id) {
            // Hand off to the run stream without consuming a new generation.
            runtime.agentRunId = active.run_id
            runtime.lastSeq = active.last_seq
            runtime.queueItemId = null
            patchState(conversationId, (current) => ({
              ...INITIAL_STATE,
              streaming: true,
              queue: current.queue,
            }))
            // The queued turn now has a run: it was accepted, so drop any pending send key.
            clearPendingSend(userIdRef.current, conversationId)
            writeActiveRun(userIdRef.current, conversationId, {
              runId: active.run_id,
              seq: active.last_seq,
              key: '',
            })
            await watchRun({
              conversationId,
              runtime,
              generation,
              controller,
              runId: active.run_id,
              idempotencyKey: '',
              onPendingTool: options.onPendingTool,
              onSettled: options.onSettled,
            })
            return
          }
          if (active?.queue_item_id) {
            runtime.queueItemId = active.queue_item_id
            continue
          }
          // Neither a run nor a queue item: the queued turn finished (or went away).
          break
        }

        if (runtime.runId !== generation) {
          return
        }
        runtime.streaming = false
        runtime.durable = false
        runtime.controller = null
        runtime.queueItemId = null
        clearActiveRun(userIdRef.current, conversationId)
        patchState(conversationId, (current) => ({
          ...current,
          streaming: false,
          runStage: null,
        }))
        try {
          await options.onSettled()
        } catch {
          // A refresh failure must not leave the waiting status stuck.
        }
      }

      void (async () => {
        const config = await resolveConfig()
        if (!config.queue_enabled) {
          runtime.resuming = false
          clearActiveRun(userIdRef.current, conversationId)
          return
        }
        if (runtime.runId !== startGeneration || runtime.streaming) {
          runtime.resuming = false
          return
        }
        const stored = readActiveRun(userIdRef.current, conversationId)

        // Server is the source of truth: probe the active run even without a
        // local record, so a second device discovers an in-flight turn.
        let active: ActiveRunState | null = null
        let probeFailed = false
        try {
          active = await agentRunsApi.activeRun(conversationId)
        } catch (caught) {
          probeFailed = true
          if (isAbortError(caught)) {
            runtime.resuming = false
            return
          }
        }
        if (runtime.runId !== startGeneration || runtime.streaming) {
          runtime.resuming = false
          return
        }

        if (active?.run_id) {
          const sameRun = stored?.runId === active.run_id
          await watch(
            active.run_id,
            sameRun && stored ? stored.seq : active.last_seq,
            sameRun && stored ? stored.key : '',
          )
          return
        }
        if (active?.queue_item_id) {
          await waitQueued(active.queue_item_id)
          return
        }

        // No active run server-side. A local record only wins when the probe
        // failed (offline); otherwise the run finished and the chat is reloaded.
        if (probeFailed && stored?.runId) {
          await watch(stored.runId, stored.seq, stored.key)
          return
        }
        runtime.resuming = false
        if (stored?.runId) {
          clearActiveRun(userIdRef.current, conversationId)
          try {
            await options.onSettled()
          } catch {
            // Ignore; there is nothing more to show.
          }
        }
      })()
    },
    [ensureRuntime, patchState, resolveConfig, watchRun],
  )

  const stop = useCallback(
    (conversationId: string | null | undefined, options?: StopStreamOptions): void => {
      if (!conversationId) {
        return
      }
      const runtime = runtimes.get(conversationId)
      if (!runtime) {
        return
      }
      // Capture the durable targets before clearing the runtime: a restored run
      // may have a `run_id` with no local `queue_item_id`.
      const wasDurable = runtime.durable
      const runId = runtime.agentRunId
      const queueItemId = runtime.queueItemId
      runtime.cancelled = true
      runtime.queue = []
      runtime.enqueuedGap = 0
      runtime.streaming = false
      runtime.resuming = false
      runtime.controller?.abort()
      if (wasDurable) {
        // The durable run keeps executing server-side after the HTTP stream is
        // aborted, so aborting the client subscription is not enough: cancel it
        // on the server. `cancelRun` also cancels a linked queue item, so the
        // item-level call is only a fallback when the run id is unknown.
        if (runId) {
          void agentRunsApi.cancelRun(runId).catch(() => {
            // A failed cancel leaves the run to finish server-side.
          })
        } else if (queueItemId) {
          void agentRunsApi.cancelTurn(conversationId, queueItemId).catch(() => {
            // A failed durable cancel leaves the run to finish server-side.
          })
        }
        clearActiveRun(userIdRef.current, conversationId)
        clearPendingSend(userIdRef.current, conversationId)
      }
      patchState(conversationId, (current) => ({ ...current, queue: [], streaming: false }))
      if (wasDurable && options?.onSettled) {
        void Promise.resolve(options.onSettled()).catch(() => {
          // A refresh failure must not undo the visible stop.
        })
      }
    },
    [patchState, runtimes],
  )

  const reset = useCallback(
    (conversationId: string | null | undefined): void => {
      if (!conversationId) {
        return
      }
      const runtime = ensureRuntime(conversationId)
      if (runtime.durable) {
        clearActiveRun(userIdRef.current, conversationId)
      }
      runtime.runId += 1
      runtime.cancelled = true
      runtime.controller?.abort()
      runtime.controller = null
      cancelFlush(runtime)
      runtime.queue = []
      runtime.enqueuedGap = 0
      runtime.streaming = false
      runtime.durable = false
      runtime.agentRunId = null
      runtime.lastSeq = 0
      runtime.idempotencyKey = null
      runtime.queueItemId = null
      runtime.resuming = false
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

  // When the chat page unmounts (navigating to other sections), do NOT abort an
  // in-flight stream: closing the SSE connection makes the server stop and skip
  // persisting the assistant reply (BR-2026-0009 — the answer was lost after
  // leaving the chat). For a durable run the server executes independently of
  // the browser; the saved run id lets a later open resume the progress. Explicit
  // "stop" and logout still abort via `stop()`/`reset()`.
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
    () => ({ get, send, stop, reset, cancelQueueItem, resume }),
    [cancelQueueItem, get, reset, resume, send, stop],
  )
}

/**
 * Single-chat adapter used by callers that stream just one conversation at a
 * time. It binds to the conversationId of the most recent `send()` and keeps
 * that chat's state rendered even across unrelated re-renders.
 */
export function useChatStream(userId: string | null = null): ChatStreamState {
  const streams = useChatStreams(userId)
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
