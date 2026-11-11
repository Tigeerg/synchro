// @vitest-environment jsdom
import { fireEvent, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Message } from '../../api/types'
import i18n from '../../i18n'
import { MessageBubble } from './MessageBubble'

const speechMocks = vi.hoisted(() => ({
  speak: vi.fn(),
  stop: vi.fn(),
  speaking: false,
}))

vi.mock('../../hooks/useSpeechSynthesis', () => ({
  useSpeechSynthesis: () => ({
    supported: true,
    speaking: speechMocks.speaking,
    voices: [],
    activeVoiceName: null,
    speak: speechMocks.speak,
    stop: speechMocks.stop,
    engine: 'browser',
    serverVoices: [],
    serverVoicesLoading: false,
    noticeKey: null,
    clearNotice: vi.fn(),
  }),
}))

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: 'm-1',
    conversation_id: 'c-1',
    sequence: 1,
    role: 'user',
    content: 'Hello',
    model: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('MessageBubble promote action', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('shows no promote icon when no handler is passed (regular chat)', () => {
    const { queryByRole } = render(<MessageBubble message={message()} />)
    expect(queryByRole('button', { name: 'Move message to a project' })).toBeNull()
  })

  it('shows the promote icon for a user message when a handler is passed (flow)', () => {
    const { getByRole } = render(
      <MessageBubble message={message({ role: 'user' })} onPromote={() => {}} />,
    )
    expect(getByRole('button', { name: 'Move message to a project' })).toBeDefined()
  })

  it('shows the promote icon for an assistant message when a handler is passed', () => {
    const { getByRole } = render(
      <MessageBubble message={message({ role: 'assistant' })} onPromote={() => {}} />,
    )
    expect(getByRole('button', { name: 'Move message to a project' })).toBeDefined()
  })

  it('calls onPromote with the message when clicked', () => {
    const onPromote = vi.fn()
    const msg = message({ role: 'assistant', id: 'm-9' })
    const { getByRole } = render(<MessageBubble message={msg} onPromote={onPromote} />)
    fireEvent.click(getByRole('button', { name: 'Move message to a project' }))
    expect(onPromote).toHaveBeenCalledWith(msg)
  })

  it('shows no branch icon when no handler is passed', () => {
    const { queryByRole } = render(<MessageBubble message={message()} />)
    expect(queryByRole('button', { name: 'Create a branch from this message' })).toBeNull()
  })

  it('calls onBranch with the message when the branch action is clicked', () => {
    const onBranch = vi.fn()
    const msg = message({ role: 'assistant', id: 'm-11' })
    const { getByRole } = render(<MessageBubble message={msg} onBranch={onBranch} />)
    fireEvent.click(getByRole('button', { name: 'Create a branch from this message' }))
    expect(onBranch).toHaveBeenCalledWith(msg)
  })
})

describe('MessageBubble message attachments', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  const files = [
    {
      id: 'att-1',
      file_id: 'file-1',
      name: 'report.pdf',
      path: 'docs/report.pdf',
      mime: 'application/pdf',
      size_bytes: 2048,
      extract_status: 'ready' as const,
      message_id: 'm-1',
      created_at: '2026-01-01T00:00:00Z',
    },
    {
      id: 'att-2',
      file_id: 'file-2',
      name: 'notes.txt',
      path: 'notes.txt',
      mime: 'text/plain',
      size_bytes: 1024,
      extract_status: 'ready' as const,
      message_id: 'm-1',
      created_at: '2026-01-01T00:00:00Z',
    },
  ]

  it('renders compact chips for the message attachments on a user message', () => {
    const { getByLabelText, getByText } = render(
      <MessageBubble message={message({ role: 'user' })} attachments={files} />,
    )
    expect(getByLabelText('Files sent with the message')).toBeDefined()
    expect(getByText('report.pdf')).toBeDefined()
    expect(getByText('notes.txt')).toBeDefined()
  })

  it('shows no chips when the message has no attachments', () => {
    const { queryByLabelText } = render(<MessageBubble message={message({ role: 'user' })} />)
    expect(queryByLabelText('Files sent with the message')).toBeNull()
  })

  it('shows chips on a pending (optimistic) message so files leave the composer', () => {
    const { queryByLabelText } = render(
      <MessageBubble message={message({ role: 'user' })} pending attachments={files} />,
    )
    expect(queryByLabelText('Files sent with the message')).not.toBeNull()
  })

  it('renders attachments on an assistant message (e.g. a generated image)', () => {
    const { getByLabelText, getByText } = render(
      <MessageBubble
        message={message({ role: 'assistant', id: 'm-1' })}
        attachments={files}
        conversationId="c-1"
      />,
    )
    expect(getByLabelText('Files sent with the message')).toBeDefined()
    expect(getByText('report.pdf')).toBeDefined()
    expect(getByText('notes.txt')).toBeDefined()
  })
})

describe('MessageBubble speak action', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    speechMocks.speak.mockClear()
    speechMocks.stop.mockClear()
    speechMocks.speaking = false
  })

  it('shows no speak button on a user message', () => {
    const { queryByRole } = render(<MessageBubble message={message()} />)
    expect(queryByRole('button', { name: 'Speak' })).toBeNull()
  })

  it('shows no speak button on a pending assistant message', () => {
    const { queryByRole } = render(
      <MessageBubble message={message({ role: 'assistant' })} pending />,
    )
    expect(queryByRole('button', { name: 'Speak' })).toBeNull()
  })

  it('speaks an assistant message when the speak button is clicked', () => {
    const { getByRole } = render(
      <MessageBubble message={message({ role: 'assistant', content: 'Hi there' })} />,
    )
    fireEvent.click(getByRole('button', { name: 'Speak' }))
    expect(speechMocks.speak).toHaveBeenCalledWith('Hi there')
  })

  it('stops playback when the speaking button is clicked again', () => {
    speechMocks.speaking = true
    const { getByRole } = render(
      <MessageBubble message={message({ role: 'assistant', content: 'Hi' })} />,
    )
    fireEvent.click(getByRole('button', { name: 'Stop speaking' }))
    expect(speechMocks.stop).toHaveBeenCalledTimes(1)
  })
})
