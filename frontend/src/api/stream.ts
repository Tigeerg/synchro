import i18n from '../i18n'
import { authFetch } from './client'
import { ApiError, errorFromResponse, isAbortError, localizeServerMessage } from './errors'
import type {
  StreamDone,
  StreamErrorPayload,
  StreamMeta,
  StreamToolEvent,
  StreamToolPhase,
  StreamToolStatus,
} from './types'

export interface StreamHandlers {
  onMeta?: (meta: StreamMeta) => void
  onDelta?: (text: string) => void
  onReplace?: (text: string) => void
  onReasoning?: (text: string) => void
  onTool?: (event: StreamToolEvent) => void
  onDone?: (done: StreamDone) => void
  onError?: (error: StreamErrorPayload) => void
}

export interface StreamResult {
  completed: boolean
  errored: boolean
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function stringField(record: Record<string, unknown>, key: string): string | null {
  const value = record[key]
  return typeof value === 'string' ? value : null
}

function numberField(record: Record<string, unknown>, key: string): number {
  const value = record[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function parseMeta(payload: unknown): StreamMeta | null {
  if (!isRecord(payload)) {
    return null
  }
  const conversationId = stringField(payload, 'conversation_id')
  const userMessageId = stringField(payload, 'user_message_id')
  const model = stringField(payload, 'model')
  if (!conversationId || !userMessageId || !model) {
    return null
  }
  return { conversation_id: conversationId, user_message_id: userMessageId, model }
}

function parseDone(payload: unknown): StreamDone | null {
  if (!isRecord(payload)) {
    return null
  }
  const messageId = stringField(payload, 'message_id')
  const model = stringField(payload, 'model')
  const title = stringField(payload, 'title')
  if (!messageId || !model || title === null) {
    return null
  }
  const usage = isRecord(payload['usage']) ? payload['usage'] : {}
  return {
    message_id: messageId,
    model,
    title,
    usage: {
      input_tokens: numberField(usage, 'input_tokens'),
      output_tokens: numberField(usage, 'output_tokens'),
      cost_rub: numberField(usage, 'cost_rub'),
    },
  }
}

function parseStreamError(payload: unknown): StreamErrorPayload {
  if (!isRecord(payload)) {
    return { code: 'unknown', message: i18n.t('stream.unknown') }
  }
  const code = stringField(payload, 'code') ?? 'unknown'
  const rawMessage = stringField(payload, 'message')
  const fallback =
    code === 'empty_response'
      ? i18n.t('stream.emptyResponse')
      : code === 'truncated'
        ? i18n.t('stream.truncated')
        : code === 'internal_error'
          ? i18n.t('stream.internalError')
          : i18n.t('stream.modelFailed')
  return { code, message: localizeServerMessage(rawMessage, fallback) }
}

function parseToolEvent(payload: unknown): StreamToolEvent | null {
  if (!isRecord(payload)) {
    return null
  }
  const skill = stringField(payload, 'skill')
  const phase = stringField(payload, 'phase')
  const status = stringField(payload, 'status')
  if (!skill || (phase !== 'start' && phase !== 'done')) {
    return null
  }
  if (status !== 'running' && status !== 'ok' && status !== 'error' && status !== 'pending') {
    return null
  }
  const summary = stringField(payload, 'summary')
  const detail = stringField(payload, 'detail')
  const action = stringField(payload, 'action')
  const callId = stringField(payload, 'call_id')
  const pendingToolId = stringField(payload, 'pending_tool_id')
  const rawArguments = payload['arguments']
  return {
    phase: phase as StreamToolPhase,
    skill,
    status: status as StreamToolStatus,
    ...(callId ? { callId } : {}),
    ...(summary ? { summary } : {}),
    ...(detail ? { detail } : {}),
    ...(action ? { action } : {}),
    ...(pendingToolId ? { pendingToolId } : {}),
    ...(isRecord(rawArguments) ? { arguments: rawArguments } : {}),
  }
}

export async function streamChatMessage(
  conversationId: string,
  content: string,
  model: string,
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<StreamResult> {
  return streamToUrl(
    `/conversations/${encodeURIComponent(conversationId)}/messages/stream`,
    content,
    model,
    handlers,
    signal,
  )
}

export async function streamBranchMessage(
  branchId: string,
  content: string,
  model: string,
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<StreamResult> {
  return streamToUrl(
    `/branches/${encodeURIComponent(branchId)}/messages/stream`,
    content,
    model,
    handlers,
    signal,
  )
}

async function streamToUrl(
  url: string,
  content: string,
  model: string,
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<StreamResult> {
  const response = await authFetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, ...(model ? { model } : {}) }),
    signal,
  })

  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  if (!response.body) {
    throw new ApiError(i18n.t('stream.emptyStream'), 0, 'empty_stream')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []
  let completed = false
  let errored = false

  const dispatch = (): void => {
    const name = eventName || 'message'
    const rawData = dataLines.join('\n')
    eventName = ''
    dataLines = []
    if (!rawData.trim()) {
      return
    }

    let payload: unknown
    try {
      payload = JSON.parse(rawData)
    } catch {
      throw new ApiError(i18n.t('stream.corrupted'), 0)
    }

    if (name === 'meta') {
      const meta = parseMeta(payload)
      if (!meta) {
        throw new ApiError(i18n.t('stream.incomplete'), 0)
      }
      handlers.onMeta?.(meta)
      return
    }

    if (name === 'delta') {
      if (isRecord(payload)) {
        const text = stringField(payload, 'text')
        if (text) {
          handlers.onDelta?.(text)
        }
      }
      return
    }

    if (name === 'replace') {
      if (isRecord(payload)) {
        const text = stringField(payload, 'text')
        if (text !== null) {
          handlers.onReplace?.(text)
        }
      }
      return
    }

    if (name === 'reasoning') {
      if (isRecord(payload)) {
        const text = stringField(payload, 'text')
        if (text) {
          handlers.onReasoning?.(text)
        }
      }
      return
    }

    if (name === 'tool') {
      const tool = parseToolEvent(payload)
      if (tool) {
        handlers.onTool?.(tool)
      }
      return
    }

    if (name === 'done') {
      const done = parseDone(payload)
      if (!done) {
        throw new ApiError(i18n.t('stream.incomplete'), 0)
      }
      completed = true
      handlers.onDone?.(done)
      return
    }

    if (name === 'error') {
      errored = true
      handlers.onError?.(parseStreamError(payload))
    }
  }

  const processLine = (rawLine: string): void => {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (!line) {
      dispatch()
      return
    }
    if (line.startsWith(':')) {
      return
    }
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const rawValue = colon === -1 ? '' : line.slice(colon + 1)
    const value = rawValue.startsWith(' ') ? rawValue.slice(1) : rawValue
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      dataLines.push(value)
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        break
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
      let lineBreak = buffer.indexOf('\n')
      while (lineBreak !== -1) {
        processLine(buffer.slice(0, lineBreak))
        buffer = buffer.slice(lineBreak + 1)
        lineBreak = buffer.indexOf('\n')
      }
    }

    buffer += decoder.decode()
    if (buffer) {
      const lines = buffer.split('\n')
      for (const line of lines) {
        processLine(line)
      }
    }
    if (dataLines.length > 0) {
      dispatch()
    }
  } finally {
    reader.releaseLock()
  }

  if (!completed && !errored) {
    throw new ApiError(i18n.t('stream.interrupted'), 0, 'stream_interrupted')
  }

  return { completed, errored }
}

export { isAbortError }
