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
}

/**
 * Run a role chain and surface each SSE event (role_start/delta/role_done/error/done).
 * Separate from the chat stream parser because the chain events are role-scoped.
 */
export async function streamRoleChain(
  conversationId: string,
  task: string,
  roles: string[] | undefined,
  onEvent: (event: ChainEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await authFetch(
    `/conversations/${encodeURIComponent(conversationId)}/chain/stream`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task, ...(roles && roles.length > 0 ? { roles } : {}) }),
      signal,
    },
  )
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
