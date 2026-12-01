// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import i18n from '../i18n'
import { assistantApi, conversationsApi, newsApi } from '../api/endpoints'
import { AssistantPage } from './AssistantPage'

vi.mock('../api/stream', () => ({ streamChatMessage: vi.fn() }))

vi.mock('react-router-dom', () => ({
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))

vi.mock('../components/layout/ShellContext', () => ({
  useShell: () => ({ openSidebar: vi.fn() }),
}))

vi.mock('../api/endpoints', () => ({
  assistantApi: {
    tasks: {
      list: vi.fn(),
      create: vi.fn(),
      update: vi.fn(),
      complete: vi.fn(),
      remove: vi.fn(),
    },
    goals: { list: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn() },
    events: { list: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn() },
    notes: { list: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn() },
    taskLists: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
    agendaToday: vi.fn(),
  },
  newsApi: {
    sources: { list: vi.fn(), create: vi.fn(), remove: vi.fn() },
    items: { list: vi.fn(), markRead: vi.fn() },
    digest: vi.fn(),
    fetch: vi.fn(),
  },
  conversationsApi: { get: vi.fn(), create: vi.fn() },
}))

type AnyRecord = Record<string, unknown>

function task(over: AnyRecord = {}): AnyRecord {
  return {
    id: 't1',
    title: 'Task today',
    description: null,
    priority: 'medium',
    due_at: null,
    due_window: null,
    due_note: null,
    status: 'open',
    category: null,
    recurrence: null,
    goal_id: null,
    event_id: null,
    project_id: null,
    conversation_id: null,
    created_at: '2026-11-16T08:00:00Z',
    updated_at: '2026-11-16T08:00:00Z',
    completed_at: null,
    ...over,
  }
}

function event(over: AnyRecord = {}): AnyRecord {
  // The calendar opens on the REAL current month (MonthCalendar uses new Date()),
  // so a fixed historical date would make the event invisible after that month
  // rolls away — a date-dependent CI failure (e.g. a Nov 16 event breaks on Dec 1).
  // Use a fixed day in the CURRENT month so the Calendar tab always shows it.
  const now = new Date()
  const inCurrentMonth = new Date(now.getFullYear(), now.getMonth(), 10, 10, 0, 0)
  return {
    id: 'e1',
    title: 'Meeting',
    starts_at: inCurrentMonth.toISOString(),
    ends_at: null,
    all_day: false,
    location: null,
    note: null,
    reminder_minutes: null,
    created_at: '2026-11-16T08:00:00Z',
    updated_at: '2026-11-16T08:00:00Z',
    ...over,
  }
}

const api = assistantApi as unknown as {
  tasks: { list: Mock; complete: Mock; remove: Mock }
  goals: { list: Mock }
  events: { list: Mock }
  notes: { list: Mock }
  taskLists: { list: Mock }
  agendaToday: Mock
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  ;(conversationsApi.create as unknown as Mock).mockResolvedValue({
    id: 'assistant-conv',
    model: 'test-model',
  })
  ;(conversationsApi.get as unknown as Mock).mockRejectedValue(new Error('not found'))
  api.tasks.list.mockResolvedValue({
    items: [
      task({ id: 't1', title: 'Task today' }),
      task({ id: 't2', title: 'Overdue task', due_at: '2026-11-15T10:00:00Z' }),
      task({
        id: 't3',
        title: 'Completed task',
        status: 'done',
        completed_at: '2026-11-16T09:00:00Z',
      }),
    ],
    total: 3,
  })
  api.goals.list.mockResolvedValue({
    items: [
      {
        id: 'g1',
        title: 'Goal A',
        description: null,
        horizon: 'month',
        status: 'active',
        project_id: null,
        created_at: '2026-11-16T08:00:00Z',
        updated_at: '2026-11-16T08:00:00Z',
      },
    ],
  })
  api.events.list.mockResolvedValue({ items: [event()] })
  api.taskLists.list.mockResolvedValue({
    items: [
      {
        id: 'l1',
        title: 'Week',
        description: null,
        position: 1,
        created_at: '2026-11-16T08:00:00Z',
        updated_at: '2026-11-16T08:00:00Z',
      },
    ],
  })
  api.notes.list.mockResolvedValue({
    items: [
      {
        id: 'n1',
        title: 'Note A',
        body: 'Note body',
        tags: ['tag'],
        created_at: '2026-11-16T08:00:00Z',
        updated_at: '2026-11-16T08:00:00Z',
      },
    ],
  })
  api.agendaToday.mockResolvedValue({
    date: '2026-11-16',
    tasks_today: [task({ id: 't1', title: 'Task today' })],
    tasks_overdue: [task({ id: 't2', title: 'Overdue task', due_at: '2026-11-15T10:00:00Z' })],
    events_today: [event()],
  })
  api.tasks.complete.mockResolvedValue(task({ id: 't1' }))
  api.tasks.remove.mockResolvedValue(undefined)
  ;(newsApi.sources.list as unknown as Mock).mockResolvedValue({ items: [], total: 0 })
  ;(newsApi.items.list as unknown as Mock).mockResolvedValue({ items: [], total: 0 })
  ;(newsApi.digest as unknown as Mock).mockResolvedValue({ sections: [], total: 0 })
})

describe('AssistantPage', () => {
  it('renders the assistant title and today agenda', async () => {
    render(<AssistantPage />)
    expect(screen.getByRole('heading', { name: 'Assistant' })).toBeTruthy()
    expect(await screen.findByText('Task today')).toBeTruthy()
    expect(screen.getByText('Overdue task')).toBeTruthy()
    expect(screen.getByText('Meeting')).toBeTruthy()
  })

  it('switches between sections', async () => {
    render(<AssistantPage />)
    await screen.findByText('Task today')

    fireEvent.click(screen.getByRole('tab', { name: 'Tasks' }))
    expect(await screen.findByText('Completed task')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Calendar' }))
    expect(await screen.findByText('Meeting')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Notes' }))
    expect(await screen.findByText('Note body')).toBeTruthy()
  })

  it('shows placeholders for mail and chat, and the news panel', async () => {
    render(<AssistantPage />)
    await screen.findByText('Task today')

    fireEvent.click(screen.getByRole('tab', { name: 'Mail' }))
    expect(await screen.findByText(/Connecting mail accounts/)).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'News' }))
    expect(await screen.findByText('No news yet')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Chat' }))
    expect(await screen.findByText(/Write to the assistant below/)).toBeTruthy()
  })

  it('marks a task complete through the API', async () => {
    render(<AssistantPage />)
    const title = await screen.findByText('Task today')
    const checkbox = title.closest('li')?.querySelector('input[type="checkbox"]') as HTMLInputElement
    fireEvent.click(checkbox)
    await waitFor(() => expect(api.tasks.complete).toHaveBeenCalledWith('t1'))
  })
})
