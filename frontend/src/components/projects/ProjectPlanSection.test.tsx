// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { TeamMember, WorkItem, WorkItemDetail } from '../../api/types'
import { ProjectPlanSection } from './ProjectPlanSection'

const listMock = vi.fn()
const teamMock = vi.fn()
const materialsMock = vi.fn()
const createMock = vi.fn()
const updateMock = vi.fn()
const getMock = vi.fn()
const acceptMock = vi.fn()
const requestChangesMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: {
    listWorkItems: (...args: unknown[]) => listMock(...args),
    team: (...args: unknown[]) => teamMock(...args),
    materials: (...args: unknown[]) => materialsMock(...args),
    createWorkItem: (...args: unknown[]) => createMock(...args),
    updateWorkItem: (...args: unknown[]) => updateMock(...args),
    getWorkItem: (...args: unknown[]) => getMock(...args),
    acceptWorkItem: (...args: unknown[]) => acceptMock(...args),
    requestChanges: (...args: unknown[]) => requestChangesMock(...args),
  },
}))

const EMPTY_MATERIALS = { source: [], working: [], result: [], archive: [], toc: [] }

function workItem(overrides: Partial<WorkItem> = {}): WorkItem {
  return {
    id: 'i1',
    project_id: 'p1',
    title: 'Task one',
    goal: null,
    expected_result: null,
    status: 'proposed',
    hold: 'none',
    assignee_kind: null,
    assignee_ref: null,
    reviewer_kind: null,
    reviewer_ref: null,
    position: 1,
    dependencies: [],
    result_summary: null,
    result_file_id: null,
    run_id: null,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    materials: [],
    ...overrides,
  }
}

function detail(overrides: Partial<WorkItemDetail> = {}): WorkItemDetail {
  return { ...workItem(), events: [], ...overrides }
}

function member(overrides: Partial<TeamMember> = {}): TeamMember {
  return {
    kind: 'agent',
    ref: 'curator',
    name: 'Coordinator',
    responsibility: null,
    model: null,
    skills: [],
    hands_off_to: null,
    reviews: null,
    active_items: 0,
    state: 'idle',
    ...overrides,
  }
}

function renderSection(): ReturnType<typeof render> {
  return render(<ProjectPlanSection projectId="p1" />)
}

describe('ProjectPlanSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    listMock.mockReset()
    teamMock.mockReset()
    materialsMock.mockReset()
    createMock.mockReset()
    updateMock.mockReset()
    getMock.mockReset()
    acceptMock.mockReset()
    requestChangesMock.mockReset()
    teamMock.mockResolvedValue({ members: [member()], human_invites_available: false })
    materialsMock.mockResolvedValue(EMPTY_MATERIALS)
  })

  it('creates a task and posts it', async () => {
    listMock.mockResolvedValue([])
    createMock.mockResolvedValue(workItem({ id: 'new', title: 'Task one' }))

    renderSection()
    await screen.findByText('No tasks in the plan yet')

    fireEvent.click(screen.getByRole('button', { name: 'New task' }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Task one' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock.mock.calls[0][0]).toBe('p1')
    expect(createMock.mock.calls[0][1]).toMatchObject({ title: 'Task one' })
  })

  it('changes the status of a task with PATCH', async () => {
    listMock.mockResolvedValue([workItem({ id: 'i1', title: 'Task one', status: 'proposed' })])
    updateMock.mockResolvedValue(workItem({ id: 'i1', title: 'Task one', status: 'ready' }))

    renderSection()
    await screen.findByText('Task one')

    fireEvent.change(screen.getByLabelText('Status: Task one'), { target: { value: 'ready' } })

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('p1', 'i1', { status: 'ready' }),
    )
  })

  it('accepts a task from the card', async () => {
    listMock.mockResolvedValue([workItem({ id: 'i1', title: 'Task one', status: 'review' })])
    getMock.mockResolvedValue(detail({ id: 'i1', title: 'Task one', status: 'review' }))
    acceptMock.mockResolvedValue(workItem({ id: 'i1', title: 'Task one', status: 'accepted' }))

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Accept' }))
    await waitFor(() => expect(acceptMock).toHaveBeenCalledWith('p1', 'i1'))
  })

  it('returns a task for rework with remarks', async () => {
    listMock.mockResolvedValue([workItem({ id: 'i1', title: 'Task one', status: 'review' })])
    getMock.mockResolvedValue(detail({ id: 'i1', title: 'Task one', status: 'review' }))
    requestChangesMock.mockResolvedValue(workItem({ id: 'i1', title: 'Task one', status: 'ready' }))

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Return for rework' }))
    fireEvent.change(screen.getByLabelText('Remarks'), { target: { value: 'Fix §3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send back' }))

    await waitFor(() =>
      expect(requestChangesMock).toHaveBeenCalledWith('p1', 'i1', {
        notes: 'Fix §3',
        to_status: 'ready',
      }),
    )
  })

  it('shows assignee and dependencies on the list', async () => {
    listMock.mockResolvedValue([
      workItem({
        id: 'i2',
        title: 'Task two',
        assignee_kind: 'agent',
        assignee_ref: 'curator',
        dependencies: ['i1'],
      }),
    ])
    renderSection()
    await screen.findByText('Task two')

    const row = screen.getByText('Task two').closest('li') as HTMLElement
    expect(within(row).getByText(/Coordinator/)).toBeTruthy()
    expect(within(row).getByText(/Dependencies: 1/)).toBeTruthy()
  })
})
