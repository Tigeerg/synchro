// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import i18n from '../../i18n'
import type { ScheduledPrompt } from '../../api/types'
import { ApiError } from '../../api/errors'
import { automationsApi } from '../../api/endpoints'
import { resetAutomationsAvailability } from './automationAvailability'
import { AutomationsPanel } from './AutomationsPanel'

vi.mock('../../api/endpoints', () => ({
  automationsApi: {
    list: vi.fn(),
    listForConversation: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
}))

const listForConversation = automationsApi.listForConversation as unknown as Mock
const create = automationsApi.create as unknown as Mock
const update = automationsApi.update as unknown as Mock
const remove = automationsApi.remove as unknown as Mock

function prompt(overrides: Partial<ScheduledPrompt> = {}): ScheduledPrompt {
  return {
    id: 'a1',
    conversation_id: 'c1',
    created_by: 'user',
    title: 'Morning brief',
    content: 'Summarize my day',
    model: null,
    interval_seconds: 3600,
    next_run_at: '2030-01-01T06:00:00Z',
    last_run_at: null,
    enabled: true,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

describe('AutomationsPanel', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    resetAutomationsAvailability()
    vi.clearAllMocks()
    listForConversation.mockResolvedValue([prompt()])
    create.mockResolvedValue(prompt({ id: 'a2' }))
    update.mockImplementation((id: string, patch: Partial<ScheduledPrompt>) =>
      Promise.resolve(prompt({ id, ...patch })),
    )
    remove.mockResolvedValue(undefined)
  })

  it('renders the automations returned for the chat', async () => {
    render(<AutomationsPanel conversationId="c1" />)
    expect(await screen.findByText('Morning brief')).toBeTruthy()
    expect(listForConversation).toHaveBeenCalledWith('c1', expect.any(AbortSignal))
  })

  it('creates a scheduled prompt with a UTC run_at', async () => {
    render(<AutomationsPanel conversationId="c1" />)
    await screen.findByText('Morning brief')

    fireEvent.click(screen.getByRole('button', { name: 'New task' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Evening wrap' } })
    fireEvent.change(screen.getByLabelText('Task text'), {
      target: { value: 'Summarize the day' },
    })
    fireEvent.change(screen.getByLabelText('Run at'), { target: { value: '2030-01-01T10:00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1))
    expect(create).toHaveBeenCalledWith('c1', {
      title: 'Evening wrap',
      content: 'Summarize the day',
      run_at: new Date('2030-01-01T10:00').toISOString(),
      interval_seconds: null,
    })
  })

  it('toggles enabled through PATCH', async () => {
    render(<AutomationsPanel conversationId="c1" />)
    const toggle = await screen.findByRole('switch', { name: 'Enable or disable the task' })

    fireEvent.click(toggle)

    await waitFor(() => expect(update).toHaveBeenCalledWith('a1', { enabled: false }))
  })

  it('deletes an automation through DELETE', async () => {
    render(<AutomationsPanel conversationId="c1" />)
    await screen.findByText('Morning brief')

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(remove).toHaveBeenCalledWith('a1'))
  })

  it('renders nothing when the feature is disabled (404)', async () => {
    listForConversation.mockRejectedValue(new ApiError('automations are disabled', 404))
    const { container } = render(<AutomationsPanel conversationId="c1" />)
    await waitFor(() => expect(container.innerHTML).toBe(''))
  })
})
