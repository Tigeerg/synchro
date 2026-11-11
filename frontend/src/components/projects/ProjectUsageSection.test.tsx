// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ProjectUsage } from '../../api/types'
import { ProjectUsageSection } from './ProjectUsageSection'

const usageMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectsApi: {
    usage: (...args: unknown[]) => usageMock(...args),
  },
}))

function usageData(
  overrides: Partial<{
    messages: number
    input_tokens: number
    output_tokens: number
    cost_rub: number
    chats: Array<{ id: string; title: string; messages: number; cost_rub: number }>
  }> = {},
): ProjectUsage {
  const conversations = (overrides.chats ?? []).map((chat) => ({
    conversation_id: chat.id,
    title: chat.title,
    messages: chat.messages,
    input_tokens: 10,
    output_tokens: 20,
    cost_rub: chat.cost_rub,
  }))
  return {
    period: { days: 30, from: '2026-01-01', to: '2026-01-30' },
    totals: {
      messages: overrides.messages ?? 5,
      input_tokens: overrides.input_tokens ?? 50,
      output_tokens: overrides.output_tokens ?? 60,
      cost_rub: overrides.cost_rub ?? 12.5,
    },
    by_conversation: conversations,
  }
}

function renderSection(projectId = 'p1'): ReturnType<typeof render> {
  return render(<ProjectUsageSection projectId={projectId} />)
}

describe('ProjectUsageSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    usageMock.mockReset()
  })

  it('fetches usage for the default 30-day period on mount', async () => {
    usageMock.mockResolvedValue(usageData())
    renderSection()
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(1))
    expect(usageMock).toHaveBeenCalledWith('p1', 30)
  })

  it('renders total metrics', async () => {
    usageMock.mockResolvedValue(usageData({ messages: 7, input_tokens: 100, output_tokens: 200, cost_rub: 25 }))
    renderSection()
    await screen.findByText('7')
    expect(screen.getByText('100')).toBeTruthy()
    expect(screen.getByText('200')).toBeTruthy()
    expect(screen.getByText(/25/)).toBeTruthy()
  })

  it('renders the by-chat list sorted by cost', async () => {
    usageMock.mockResolvedValue(
      usageData({
        chats: [
          { id: 'c1', title: 'Cheap', messages: 1, cost_rub: 5 },
          { id: 'c2', title: 'Costly', messages: 3, cost_rub: 50 },
        ],
      }),
    )
    renderSection()
    await screen.findByText('Costly')
    expect(screen.getByText('Cheap')).toBeTruthy()
    const list = screen.getByRole('list')
    expect(list.children[0]?.textContent).toContain('Costly')
  })

  it('shows the "more" toggle when there are more than 5 chats and expands on click', async () => {
    const chats = Array.from({ length: 7 }, (_, index) => ({
      id: `c${index}`,
      title: `Chat ${index}`,
      messages: 1,
      cost_rub: index,
    }))
    usageMock.mockResolvedValue(usageData({ chats }))
    renderSection()
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(1))
    const moreButton = await screen.findByRole('button', { name: /more chats|more chat/ })
    expect(moreButton).toBeTruthy()
    // Only top 5 are listed by default.
    fireEvent.click(moreButton)
    await screen.findByText('Chat 0')
  })

  it('renders the empty state when there is no data', async () => {
    usageMock.mockResolvedValue(usageData({ chats: [] }))
    renderSection()
    await screen.findByText('By chat')
    expect(screen.getByText('No data for the selected period yet.')).toBeTruthy()
  })

  it('renders an error alert when the request fails', async () => {
    usageMock.mockRejectedValue(new Error('network'))
    renderSection()
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Could not load the project usage.')
  })

  it('calls the api with the new days when the period changes', async () => {
    usageMock.mockResolvedValue(usageData())
    renderSection()
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: '7 days' }))
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(2))
    expect(usageMock).toHaveBeenLastCalledWith('p1', 7)
  })

  it('sends days=0 for the all-time period', async () => {
    usageMock.mockResolvedValue(usageData())
    renderSection()
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: 'All time' }))
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(2))
    expect(usageMock).toHaveBeenLastCalledWith('p1', 0)
  })

  it('retries via the retry button after an error', async () => {
    usageMock.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(usageData())
    renderSection()
    const alert = await screen.findByRole('alert')
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(usageMock).toHaveBeenCalledTimes(2))
    await screen.findByText('Messages')
  })
})