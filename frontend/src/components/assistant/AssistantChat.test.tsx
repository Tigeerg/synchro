// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import i18n from '../../i18n'
import { conversationsApi, listPendingTools, resolvePendingTool } from '../../api/endpoints'
import { streamChatMessage } from '../../api/stream'
import { AssistantChat } from './AssistantChat'

vi.mock('../../api/endpoints', () => ({
  conversationsApi: { get: vi.fn(), create: vi.fn(), update: vi.fn(), messages: vi.fn() },
  listPendingTools: vi.fn(),
  getPendingTool: vi.fn(),
  resolvePendingTool: vi.fn(),
}))
vi.mock('../../api/stream', () => ({ streamChatMessage: vi.fn() }))

describe('AssistantChat', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    localStorage.clear()
    ;(conversationsApi.create as unknown as Mock).mockResolvedValue({
      id: 'c1',
      model: 'm',
      hidden: true,
    })
    ;(conversationsApi.messages as unknown as Mock).mockResolvedValue({ items: [], has_more: false })
    ;(streamChatMessage as unknown as Mock).mockResolvedValue(undefined)
    ;(listPendingTools as unknown as Mock).mockResolvedValue([])
  })

  it('restores a pending confirmation after opening and shows its result', async () => {
    ;(listPendingTools as unknown as Mock).mockResolvedValue([
      {
        id: 'pt-1',
        skill_key: 'delete_file',
        summary: 'Delete old notes',
        arguments: { name: 'notes.txt' },
        status: 'pending',
        result: null,
        detail: null,
        created_at: '2026-12-02T00:00:00Z',
        started_at: null,
        resolved_at: null,
        already_resolved: false,
        conflict: false,
      },
    ])
    ;(resolvePendingTool as unknown as Mock).mockResolvedValue({
      id: 'pt-1',
      skill_key: 'delete_file',
      summary: 'Delete old notes',
      arguments: { name: 'notes.txt' },
      status: 'approved',
      result: 'File deleted',
      detail: null,
      created_at: '2026-12-02T00:00:00Z',
      started_at: '2026-12-02T00:00:01Z',
      resolved_at: '2026-12-02T00:00:02Z',
      already_resolved: false,
      conflict: false,
    })

    render(<AssistantChat section="chat" expanded />)

    expect(await screen.findByText('Delete old notes')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText('File deleted')).toBeTruthy()
    expect(resolvePendingTool).toHaveBeenCalledWith('c1', 'pt-1', true)
  })

  it('restores persisted history on mount and strips the section prefix', async () => {
    ;(conversationsApi.messages as unknown as Mock).mockResolvedValue({
      items: [
        {
          id: 'm1',
          conversation_id: 'c1',
          sequence: 1,
          role: 'user',
          content: 'Section: Today.\nWhat about my tasks?',
          model: null,
          input_tokens: 0,
          output_tokens: 0,
          cost_rub: 0,
          created_at: '2026-11-19T08:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'c1',
          sequence: 2,
          role: 'assistant',
          content: 'You have three tasks today.',
          model: 'm',
          input_tokens: 0,
          output_tokens: 0,
          cost_rub: 0,
          created_at: '2026-11-19T08:00:01Z',
        },
      ],
      has_more: false,
    })
    render(<AssistantChat section="chat" expanded />)
    // The user turn is shown without the "Section: …" service line.
    expect(await screen.findByText('What about my tasks?')).toBeTruthy()
    expect(screen.getByText('You have three tasks today.')).toBeTruthy()
    expect(screen.queryByText(/Section:/)).toBeNull()
  })

  it('makes the message list its own scroll container with a height cap', async () => {
    render(<AssistantChat section="today" />)
    const textbox = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(textbox, { target: { value: 'hello' } })
    fireEvent.keyDown(textbox, { key: 'Enter' })

    await waitFor(() => expect(screen.getByText('hello')).toBeTruthy())
    const list = screen.getByText('hello').closest('[aria-live="polite"]') as HTMLElement
    expect(list).toBeTruthy()
    // The scroll container itself must carry the overflow and the height cap;
    // otherwise the content is merely clipped by an outer wrapper and cannot
    // be scrolled (the bug this guards against).
    expect(list.className).toContain('overflow-y-auto')
    expect(list.className).toContain('max-h-32')
  })

  it('renders the expanded chat as a normal opaque list (no fade mask)', async () => {
    render(<AssistantChat section="chat" expanded />)
    const textbox = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(textbox, { target: { value: 'hi there' } })
    fireEvent.keyDown(textbox, { key: 'Enter' })

    await waitFor(() => expect(screen.getByText('hi there')).toBeTruthy())
    const list = screen.getByText('hi there').closest('[aria-live="polite"]') as HTMLElement
    expect(list.className).toContain('overflow-y-auto')
    expect(list.className).not.toContain('mask-image')
  })
})