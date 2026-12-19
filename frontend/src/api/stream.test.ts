import { describe, expect, it, vi } from 'vitest'
import { streamChatMessage } from './stream'
import type { StreamToolEvent } from './types'

const { authFetch } = vi.hoisted(() => ({ authFetch: vi.fn() }))

vi.mock('./client', () => ({ authFetch }))

function sse(body: string): Response {
  return new Response(body, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

function frame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
}

describe('streamChatMessage tool events', () => {
  it('parses tool start and done without breaking text and done', async () => {
    authFetch.mockResolvedValueOnce(
      sse(
        frame('meta', {
          conversation_id: 'c1',
          user_message_id: 'u1',
          model: 'mock',
        }) +
          frame('tool', { phase: 'start', skill: 'search_history', status: 'running' }) +
          frame('delta', { text: 'Ответ' }) +
          frame('tool', {
            phase: 'done',
            skill: 'search_history',
            status: 'ok',
            summary: 'найдено 1',
          }) +
          frame('done', {
            message_id: 'm1',
            model: 'mock',
            title: 'Chat',
            usage: { input_tokens: 1, output_tokens: 2, cost_rub: 0 },
          }),
      ),
    )

    const tools: StreamToolEvent[] = []
    const deltas: string[] = []
    let completed = false
    const result = await streamChatMessage('c1', 'hello', 'mock', {
      onTool: (event) => tools.push(event),
      onDelta: (text) => deltas.push(text),
      onDone: () => {
        completed = true
      },
    }, new AbortController().signal)

    expect(tools).toEqual([
      { phase: 'start', skill: 'search_history', status: 'running' },
      { phase: 'done', skill: 'search_history', status: 'ok', summary: 'найдено 1' },
    ])
    expect(deltas).toEqual(['Ответ'])
    expect(completed).toBe(true)
    expect(result).toEqual({ completed: true, errored: false })
  })

  it('parses a pending tool event and carries pendingToolId (confirm dialog)', async () => {
    authFetch.mockResolvedValueOnce(
      sse(
        frame('meta', { conversation_id: 'c1', user_message_id: 'u1', model: 'mock' }) +
          frame('tool', {
            phase: 'done',
            skill: 'apply_preset_to_chat',
            status: 'pending',
            summary: 'Применить пресет',
            pending_tool_id: 'pt-1',
            arguments: { preset: 'business_documents', chat_id: 'c1' },
          }) +
          frame('done', {
            message_id: 'm1',
            model: 'mock',
            title: 'Chat',
            usage: { input_tokens: 1, output_tokens: 2, cost_rub: 0 },
          }),
      ),
    )

    const tools: StreamToolEvent[] = []
    await streamChatMessage('c1', 'hi', 'mock', {
      onTool: (event) => tools.push(event),
    }, new AbortController().signal)

    expect(tools).toEqual([
      {
        phase: 'done',
        skill: 'apply_preset_to_chat',
        status: 'pending',
        summary: 'Применить пресет',
        pendingToolId: 'pt-1',
        arguments: { preset: 'business_documents', chat_id: 'c1' },
      },
    ])
  })

  it('ignores malformed tool payloads', async () => {
    authFetch.mockResolvedValueOnce(
      sse(
        frame('tool', { phase: 'start', skill: 'search_history' }) +
          frame('done', {
            message_id: 'm1',
            model: 'mock',
            title: 'Chat',
            usage: { input_tokens: 0, output_tokens: 0, cost_rub: 0 },
          }),
      ),
    )

    const onTool = vi.fn()
    await streamChatMessage('c1', 'hello', 'mock', { onTool }, new AbortController().signal)
    expect(onTool).not.toHaveBeenCalled()
  })

  it('parses a replace event with the corrected answer', async () => {
    authFetch.mockResolvedValueOnce(
      sse(
        frame('meta', { conversation_id: 'c1', user_message_id: 'u1', model: 'mock' }) +
          frame('delta', { text: 'old answer' }) +
          frame('replace', { text: 'fixed answer' }) +
          frame('done', {
            message_id: 'm1',
            model: 'mock',
            title: 'Chat',
            usage: { input_tokens: 1, output_tokens: 2, cost_rub: 0 },
          }),
      ),
    )

    const deltas: string[] = []
    const replacements: string[] = []
    let completed = false
    await streamChatMessage('c1', 'hello', 'mock', {
      onDelta: (text) => deltas.push(text),
      onReplace: (text) => replacements.push(text),
      onDone: () => {
        completed = true
      },
    }, new AbortController().signal)

    expect(deltas).toEqual(['old answer'])
    expect(replacements).toEqual(['fixed answer'])
    expect(completed).toBe(true)
  })
})
