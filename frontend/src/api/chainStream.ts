import { authFetch } from './client'
import { errorFromResponse } from './errors'

export interface ChainEvent {
  kind: string
  role: string
  index: number
  total: number
  text: string
  error: string
  messageId: string
  branchId: string
}

/**
 * Run a role chain and surface each SSE event (role_start/delta/role_done/error/done).
 * Separate from the chat stream parser because the chain events are role-scoped.
 */
async function runChainStream(
  path: string,
  body: Record<string, unknown>,
  onEvent: (event: ChainEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await authFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  if (!response.body) {
    return
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []

  const dispatch = (): void => {
    const name = eventName || 'message'
    const raw = dataLines.join('\n')
    eventName = ''
    dataLines = []
    if (!raw.trim()) {
      return
    }
    let payload: Record<string, unknown>
    try {
      payload = JSON.parse(raw) as Record<string, unknown>
    } catch {
      return
    }
    onEvent({
      kind: name,
      role: typeof payload.role === 'string' ? payload.role : '',
      index: typeof payload.index === 'number' ? payload.index : 0,
      total: typeof payload.total === 'number' ? payload.total : 0,
      text: typeof payload.text === 'string' ? payload.text : '',
      error: typeof payload.error === 'string' ? payload.error : '',
      messageId: typeof payload.message_id === 'string' ? payload.message_id : '',
      branchId: typeof payload.branch_id === 'string' ? payload.branch_id : '',
    })
  }

  for (;;) {
    const { value, done } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })
    let newline = buffer.indexOf('\n')
    while (newline !== -1) {
      const line = buffer.slice(0, newline).replace(/\r$/, '')
      buffer = buffer.slice(newline + 1)
      if (line === '') {
        dispatch()
      } else if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
      newline = buffer.indexOf('\n')
    }
  }
  dispatch()
}

/** Run a task through a role chain in the main thread. */
export function streamRoleChain(
  conversationId: string,
  task: string,
  roles: string[] | undefined,
  onEvent: (event: ChainEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  return runChainStream(
    `/conversations/${encodeURIComponent(conversationId)}/chain/stream`,
    { task, ...(roles && roles.length > 0 ? { roles } : {}) },
    onEvent,
    signal,
  )
}

/** Run one role as a subagent whose result lands in a separate branch. */
export function streamSubagent(
  conversationId: string,
  task: string,
  role: string,
  onEvent: (event: ChainEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  return runChainStream(
    `/conversations/${encodeURIComponent(conversationId)}/subagents/stream`,
    { task, role },
    onEvent,
    signal,
  )
}
