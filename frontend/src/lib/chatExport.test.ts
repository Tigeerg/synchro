// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { conversationsApi } from '../api/endpoints'
import type { AttachmentRead, Message } from '../api/types'
import i18n from '../i18n'
import {
  chatExportMarkdown,
  fetchChatMessages,
  sanitizeFilename,
} from './chatExport'

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: 'm1',
    conversation_id: 'c1',
    sequence: 1,
    role: 'user',
    content: 'Hello world',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-11-09T10:00:00Z',
    ...overrides,
  }
}

function attachment(overrides: Partial<AttachmentRead> = {}): AttachmentRead {
  return {
    id: 'att-1',
    file_id: 'file-1',
    name: 'report.pdf',
    path: 'docs/report.pdf',
    mime: 'application/pdf',
    size_bytes: 2048,
    extract_status: 'ready',
    created_at: '',
    ...overrides,
  }
}

describe('sanitizeFilename', () => {
  it('strips path and control characters', () => {
    expect(sanitizeFilename('a/b\\c:d*e?f"g<h>i|j')).toBe('a-b-c-d-e-f-g-h-i-j')
  })

  it('trims trailing dots/spaces and collapses whitespace', () => {
    expect(sanitizeFilename('  My  chat..  ')).toBe('My chat')
  })

  it('caps length to 80 chars', () => {
    expect(sanitizeFilename('x'.repeat(200))).toHaveLength(80)
  })

  it('falls back when only invalid content remains', () => {
    expect(sanitizeFilename('...')).toBe('chat')
    expect(sanitizeFilename('')).toBe('chat')
  })
})

function buildMarkdown(
  title: string,
  messages: Message[],
  attachments: AttachmentRead[],
): string {
  return chatExportMarkdown({
    title,
    exportedAt: new Date('2026-11-09T12:00:00Z'),
    messages,
    attachments,
  })
}

describe('chatExportMarkdown', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('writes a header with title and exported line', () => {
    const out = buildMarkdown('My chat', [], [])
    expect(out).toContain('# My chat')
    expect(out).toContain('Exported: ')
  })

  it('renders a role block with date, content, and model when present', () => {
    const out = buildMarkdown(
      'Chat',
      [
        message({ role: 'user', content: 'Hi', model: null }),
        message({ id: 'm2', sequence: 2, role: 'assistant', content: 'Hello', model: 'gpt-oss-20b' }),
      ],
      [],
    )
    expect(out).toContain('### User')
    expect(out).toContain('### Assistant · gpt-oss-20b')
    expect(out).toContain('Hi')
    expect(out).toContain('Hello')
  })

  it('skips empty content', () => {
    const out = buildMarkdown('Chat', [message({ content: '   ' })], [])
    expect(out).toContain('### User')
    // Only the H3 heading and the date line appear after the header.
    expect(out).not.toContain('\nHello world\n')
  })

  it('lists bound attachments under the message and unbound files in a separate section', () => {
    const out = buildMarkdown(
      'Chat',
      [message({ id: 'm1' })],
      [
        attachment({ id: 'a1', name: 'report.pdf', message_id: 'm1' }),
        attachment({ id: 'a2', name: 'free.txt', message_id: null }),
      ],
    )
    expect(out).toContain('**Attachments:** `report.pdf`')
    expect(out).toContain('### Attachments')
    expect(out).toContain('`free.txt`')
  })

  it('separates message blocks with a horizontal rule', () => {
    const out = buildMarkdown('Chat', [message({ sequence: 1 }), message({ id: 'm2', sequence: 2 })], [])
    const rules = out.split('\n').filter((line) => line === '---')
    expect(rules).toHaveLength(1)
  })
})

describe('fetchChatMessages', () => {
  it('walks pagination until has_more is false and sorts oldest-first', async () => {
    const calls: Array<{ limit?: number; beforeSequence?: number }> = []
    const firstPage = [message({ id: 'm1', sequence: 1 }), message({ id: 'm2', sequence: 2 })]
    const secondPage = [message({ id: 'm3', sequence: 3 })]
    const spy = vi.spyOn(conversationsApi, 'messages').mockImplementation(async (_id, query) => {
      calls.push({ limit: query?.limit, beforeSequence: query?.beforeSequence })
      if (calls.length === 1) {
        return { items: firstPage, has_more: true }
      }
      return { items: secondPage, has_more: false }
    })

    const all = await fetchChatMessages('c1')
    expect(all.map((item) => item.sequence)).toEqual([1, 2, 3])
    expect(calls).toHaveLength(2)
    expect(calls[1].beforeSequence).toBe(1)
    spy.mockRestore()
  })
})