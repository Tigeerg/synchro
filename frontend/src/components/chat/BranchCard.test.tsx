// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { BranchRead, Message } from '../../api/types'
import { branchesApi } from '../../api/endpoints'
import i18n from '../../i18n'
import { BranchCard } from './BranchCard'

vi.mock('../../api/endpoints', () => ({
  branchesApi: {
    list: vi.fn(),
    create: vi.fn(),
    remove: vi.fn(),
    messages: vi.fn(),
    merge: vi.fn(),
  },
  speechApi: {
    voices: vi.fn(async () => ({ items: [] })),
    tts: vi.fn(async () => new Blob(['audio'], { type: 'audio/wav' })),
  },
}))

const branch: BranchRead = {
  id: 'b-1',
  conversation_id: 'c-1',
  parent_message_id: 'm-1',
  title: 'Deep dive',
  message_count: 1,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const assistant: Message = {
  id: 'bm-1',
  conversation_id: 'c-1',
  sequence: 2,
  role: 'assistant',
  content: 'Branch reply',
  model: 'm',
  input_tokens: 0,
  output_tokens: 0,
  cost_rub: 0,
  created_at: '2026-01-01T00:00:00Z',
}

describe('BranchCard', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    vi.clearAllMocks()
    vi.mocked(branchesApi.messages).mockResolvedValue({ items: [assistant], has_more: false })
    vi.mocked(branchesApi.merge).mockResolvedValue({ ...assistant })
    vi.mocked(branchesApi.remove).mockResolvedValue(undefined)
  })

  it('is collapsed by default and loads messages when expanded', async () => {
    render(<BranchCard branch={branch} conversationId="c-1" model="m" onChanged={() => {}} />)
    expect(branchesApi.messages).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Expand branch' }))
    await waitFor(() => expect(branchesApi.messages).toHaveBeenCalledWith('b-1'))
    expect(await screen.findByText('Branch reply')).toBeDefined()
  })

  it('opens when defaultOpen and renders message contents', async () => {
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={() => {}} defaultOpen />,
    )
    await waitFor(() => expect(branchesApi.messages).toHaveBeenCalledWith('b-1'))
    expect(await screen.findByText('Branch reply')).toBeDefined()
  })

  it('merges with the last assistant reply content', async () => {
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={() => {}} defaultOpen />,
    )
    await screen.findByText('Branch reply')
    fireEvent.click(screen.getByRole('button', { name: 'Move output to the main feed' }))
    fireEvent.click(screen.getByRole('button', { name: 'Move output to the main feed' }))
    await waitFor(() => expect(branchesApi.merge).toHaveBeenCalledWith('b-1', 'Branch reply'))
  })

  it('confirms before calling remove', async () => {
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={() => {}} defaultOpen />,
    )
    await screen.findByText('Branch reply')
    fireEvent.click(screen.getByRole('button', { name: 'Delete branch' }))
    expect(branchesApi.remove).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm deletion' }))
    await waitFor(() => expect(branchesApi.remove).toHaveBeenCalledWith('b-1'))
  })
})
