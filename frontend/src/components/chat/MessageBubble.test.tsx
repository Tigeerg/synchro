// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AttachmentRead, Message, WorkspaceFile } from '../../api/types'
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

describe('MessageBubble refine actions', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('calls onRefine in check and rewrite modes and shows status', async () => {
    const onRefine = vi
      .fn()
      .mockResolvedValueOnce({
        message_id: 'm-12',
        changed: false,
        content: '4',
        issues: [],
        usage: { input_tokens: 1, output_tokens: 1, cost_rub: 0.01 },
      })
      .mockResolvedValueOnce({
        message_id: 'm-12',
        changed: true,
        content: 'Four is the answer.',
        issues: [],
        usage: { input_tokens: 1, output_tokens: 1, cost_rub: 0.01 },
      })
    const msg = message({ role: 'assistant', id: 'm-12', content: '4' })
    render(<MessageBubble message={msg} onRefine={onRefine} />)

    fireEvent.click(screen.getByRole('button', { name: 'Check answer' }))
    await waitFor(() => expect(onRefine).toHaveBeenCalledWith(msg, 'check'))
    await screen.findByText('No issues found.')

    fireEvent.click(screen.getByRole('button', { name: 'Rewrite differently' }))
    await waitFor(() => expect(onRefine).toHaveBeenCalledWith(msg, 'rewrite'))
    await screen.findByText('Answer updated.')
  })

  it('shows a readable error when refine fails', async () => {
    const onRefine = vi.fn().mockRejectedValue(new Error('network'))
    render(
      <MessageBubble
        message={message({ role: 'assistant', id: 'm-13' })}
        onRefine={onRefine}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Check answer' }))
    await screen.findByRole('alert')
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

describe('MessageBubble document citations', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  function attachment(overrides: Partial<AttachmentRead> = {}): AttachmentRead {
    return {
      id: 'att-1',
      file_id: 'file-1',
      name: 'договор.docx',
      path: 'договор.docx',
      mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      size_bytes: 1024,
      extract_status: 'ready',
      message_id: null,
      created_at: '2026-01-01T00:00:00Z',
      ...overrides,
    }
  }

  function workspaceFile(overrides: Partial<WorkspaceFile> = {}): WorkspaceFile {
    return {
      id: 'ws-1',
      path: 'docs/договор.docx',
      name: 'договор.docx',
      mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      size_bytes: 2048,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
      extract_status: 'ready',
      extract_error: null,
      extracted_at: null,
      ...overrides,
    }
  }

  it('prefers a project file for a citation and passes the line range', () => {
    const onOpenWorkspaceFile = vi.fn()
    const onViewAttachment = vi.fn()
    const file = workspaceFile()
    const attachmentRow = attachment()
    render(
      <MessageBubble
        message={message({
          role: 'assistant',
          content: 'См. договор.docx, строки 12–18.',
        })}
        allAttachments={[attachmentRow]}
        workspaceFiles={[file]}
        onViewAttachment={onViewAttachment}
        onOpenWorkspaceFile={onOpenWorkspaceFile}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'договор.docx, строки 12–18' }))
    expect(onOpenWorkspaceFile).toHaveBeenCalledWith(file, { start: 12, end: 18 })
    expect(onViewAttachment).not.toHaveBeenCalled()
  })

  it('opens a chat attachment citation when no workspace files are provided', () => {
    const onViewAttachment = vi.fn()
    const attachmentRow = attachment({ name: 'notes.txt', path: 'notes.txt' })
    render(
      <MessageBubble
        message={message({
          role: 'assistant',
          content: 'Смотри notes.txt, строка 3.',
        })}
        attachments={[attachmentRow]}
        onViewAttachment={onViewAttachment}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'notes.txt, строка 3' }))
    expect(onViewAttachment).toHaveBeenCalledWith(attachmentRow, { start: 3, end: 3 })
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
