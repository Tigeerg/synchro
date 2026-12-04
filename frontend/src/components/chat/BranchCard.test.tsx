// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { BranchRead, Message } from '../../api/types'
import { ApiError } from '../../api/errors'
import { agentRunsApi, branchesApi } from '../../api/endpoints'
import { streamBranchMessage } from '../../api/stream'
import i18n from '../../i18n'
import { BranchCard } from './BranchCard'

vi.mock('../../api/endpoints', () => ({
  branchesApi: {
    list: vi.fn(),
    create: vi.fn(),
    remove: vi.fn(),
    messages: vi.fn(),
    merge: vi.fn(),
    enqueueTurn: vi.fn(),
  },
  agentRunsApi: {
    config: vi.fn(),
    enqueueTurn: vi.fn(),
    listTurns: vi.fn(),
    cancelTurn: vi.fn(),
    cancelRun: vi.fn(),
    getRun: vi.fn(),
  },
  speechApi: {
    voices: vi.fn(async () => ({ items: [] })),
    tts: vi.fn(async () => new Blob(['audio'], { type: 'audio/wav' })),
  },
}))

vi.mock('../../api/stream', () => ({ streamBranchMessage: vi.fn() }))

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
    vi.mocked(agentRunsApi.config).mockReset()
    vi.mocked(agentRunsApi.enqueueTurn).mockReset()
    vi.mocked(agentRunsApi.listTurns).mockReset()
    vi.mocked(agentRunsApi.getRun).mockReset()
    vi.mocked(branchesApi.enqueueTurn).mockReset()
    vi.mocked(streamBranchMessage).mockReset()
    vi.mocked(branchesApi.messages).mockResolvedValue({ items: [assistant], has_more: false })
    vi.mocked(branchesApi.merge).mockResolvedValue({ ...assistant })
    vi.mocked(branchesApi.remove).mockResolvedValue(undefined)
    // Default: the durable queue is off, so every test keeps the interactive path.
    vi.mocked(agentRunsApi.config).mockResolvedValue({ queue_enabled: false, journal_enabled: false })
    vi.mocked(streamBranchMessage).mockResolvedValue({ completed: true, errored: false })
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

  it('sends through the durable queue and follows the run to completion', async () => {
    vi.mocked(agentRunsApi.config).mockResolvedValue({
      queue_enabled: true,
      journal_enabled: true,
    })
    vi.mocked(branchesApi.enqueueTurn).mockResolvedValue({
      queue_item_id: 'item-1',
      run_id: 'run-1',
      status: 'queued',
      queue_position: 1,
    })
    vi.mocked(agentRunsApi.getRun).mockResolvedValue({
      id: 'run-1',
      conversation_id: 'c-1',
      status: 'done',
      model: 'm',
      last_seq: 1,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: 'Final answer',
      error: null,
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    const onChanged = vi.fn()
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={onChanged} defaultOpen />,
    )
    await screen.findByText('Branch reply')
    expect(branchesApi.messages).toHaveBeenCalledTimes(1)

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message to branch' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalled())

    expect(branchesApi.enqueueTurn).toHaveBeenCalledTimes(1)
    const [branchId, payload, key] = vi.mocked(branchesApi.enqueueTurn).mock.calls[0]!
    expect(branchId).toBe('b-1')
    expect(payload.content).toBe('hello')
    expect(typeof key).toBe('string')
    expect(key.length).toBeGreaterThan(0)
    // The run is polled and the interactive stream is not used.
    expect(vi.mocked(agentRunsApi.getRun).mock.calls[0]?.[0]).toBe('run-1')
    expect(streamBranchMessage).not.toHaveBeenCalled()
    // Messages are re-read after the run settles.
    expect(vi.mocked(branchesApi.messages).mock.calls.length).toBeGreaterThanOrEqual(2)
  })

  it('shows the run error when a durable branch run fails', async () => {
    vi.mocked(agentRunsApi.config).mockResolvedValue({
      queue_enabled: true,
      journal_enabled: true,
    })
    vi.mocked(branchesApi.enqueueTurn).mockResolvedValue({
      queue_item_id: 'item-e',
      run_id: 'run-e',
      status: 'queued',
      queue_position: 1,
    })
    vi.mocked(agentRunsApi.getRun).mockResolvedValue({
      id: 'run-e',
      conversation_id: 'c-1',
      status: 'failed',
      model: 'm',
      last_seq: 0,
      input_tokens: 0,
      output_tokens: 0,
      cost_rub: 0,
      partial_text: null,
      error: 'boom',
      created_at: 'now',
      started_at: 'now',
      finished_at: 'now',
    })
    const onChanged = vi.fn()
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={onChanged} defaultOpen />,
    )
    await screen.findByText('Branch reply')

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message to branch' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(await screen.findByText('boom')).toBeDefined()
  })

  it('shows an error when the accepted branch turn never produces a run', async () => {
    vi.mocked(agentRunsApi.config).mockResolvedValue({
      queue_enabled: true,
      journal_enabled: true,
    })
    vi.mocked(branchesApi.enqueueTurn).mockResolvedValue({
      queue_item_id: 'item-x',
      run_id: null,
      status: 'queued',
      queue_position: 1,
    })
    vi.mocked(agentRunsApi.listTurns).mockResolvedValue([
      {
        id: 'item-x',
        conversation_id: 'c-1',
        status: 'failed',
        mode: 'enqueue',
        content_preview: 'hello',
        run_id: null,
        attempts: 1,
        error: 'boom',
        created_at: 'now',
        started_at: null,
        finished_at: 'now',
      },
    ])
    const onChanged = vi.fn()
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={onChanged} defaultOpen />,
    )
    await screen.findByText('Branch reply')

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message to branch' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(await screen.findByText('Could not finish the response. Try again.')).toBeDefined()
    expect(streamBranchMessage).not.toHaveBeenCalled()
  })

  it('falls back to the interactive stream when durable branch turns are unsupported', async () => {
    vi.mocked(agentRunsApi.config).mockResolvedValue({
      queue_enabled: true,
      journal_enabled: true,
    })
    vi.mocked(branchesApi.enqueueTurn).mockRejectedValue(
      new ApiError('durable turns are disabled', 404),
    )
    const onChanged = vi.fn()
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={onChanged} defaultOpen />,
    )
    await screen.findByText('Branch reply')

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message to branch' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(branchesApi.enqueueTurn).toHaveBeenCalledTimes(1)
    expect(streamBranchMessage).toHaveBeenCalledTimes(1)
    expect(vi.mocked(streamBranchMessage).mock.calls[0]?.[1]).toBe('hello')
  })

  it('keeps the interactive stream when the durable queue is disabled', async () => {
    const onChanged = vi.fn()
    render(
      <BranchCard branch={branch} conversationId="c-1" model="m" onChanged={onChanged} defaultOpen />,
    )
    await screen.findByText('Branch reply')

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send message to branch' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(branchesApi.enqueueTurn).not.toHaveBeenCalled()
    expect(streamBranchMessage).toHaveBeenCalledTimes(1)
  })
})
