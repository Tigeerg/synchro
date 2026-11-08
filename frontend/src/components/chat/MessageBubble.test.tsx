// @vitest-environment jsdom
import { fireEvent, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Message } from '../../api/types'
import i18n from '../../i18n'
import { MessageBubble } from './MessageBubble'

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

  it('hides the chips on a pending (optimistic) message', () => {
    const { queryByLabelText } = render(
      <MessageBubble message={message({ role: 'user' })} pending attachments={files} />,
    )
    expect(queryByLabelText('Files sent with the message')).toBeNull()
  })
})
