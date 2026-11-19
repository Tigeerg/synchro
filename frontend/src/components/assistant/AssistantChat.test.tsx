// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import i18n from '../../i18n'
import { conversationsApi } from '../../api/endpoints'
import { streamChatMessage } from '../../api/stream'
import { AssistantChat } from './AssistantChat'

vi.mock('../../api/endpoints', () => ({
  conversationsApi: { get: vi.fn(), create: vi.fn(), update: vi.fn() },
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
    ;(streamChatMessage as unknown as Mock).mockResolvedValue(undefined)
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