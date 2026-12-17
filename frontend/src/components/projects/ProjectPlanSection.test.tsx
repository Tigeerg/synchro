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
const runMock = vi.fn()
const cancelMock = vi.fn()
const getRunMock = vi.fn()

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
    runWorkItem: (...args: unknown[]) => runMock(...args),
    cancelWorkItem: (...args: unknown[]) => cancelMock(...args),
  },
  agentRunsApi: {
    getRun: (...args: unknown[]) => getRunMock(...args),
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
    runMock.mockReset()
    cancelMock.mockReset()
    getRunMock.mockReset()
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
    getMock.mockResolvedValue(detail())

    renderSection()
    await screen.findByText('Task one')

    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(await within(dialog).findByLabelText('Status'), { target: { value: 'ready' } })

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
      workItem({ id: 'i1', title: 'Prerequisite' }),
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
    expect(within(row).getByRole('button', { name: 'Prerequisite' })).toBeTruthy()
    getMock.mockResolvedValue(detail({ title: 'Prerequisite' }))
    fireEvent.click(within(row).getByRole('button', { name: 'Prerequisite' }))
    await waitFor(() => expect(getMock).toHaveBeenCalledWith('p1', 'i1', expect.any(AbortSignal)))
  })

  it('searches and combines status and assignee filters', async () => {
    listMock.mockResolvedValue([
      workItem({ title: 'Design brief', status: 'ready', assignee_kind: 'agent', assignee_ref: 'curator' }),
      workItem({ id: 'i2', title: 'Other brief', status: 'proposed' }),
    ])
    renderSection()
    await screen.findByText('Design brief')
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'brief' } })
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'ready' } })
    fireEvent.change(screen.getByLabelText('Assignee'), { target: { value: 'agent:curator' } })
    expect(screen.getByText('Design brief')).toBeTruthy()
    expect(screen.queryByText('Other brief')).toBeNull()
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'not found' } })
    expect(screen.queryByText('Design brief')).toBeNull()
  })

  it('persists changed priority from the edit form and sorts by it', async () => {
    listMock.mockResolvedValue([
      workItem({ title: 'Normal task', position: 1 }),
      workItem({ id: 'i2', title: 'Urgent task', priority: 'urgent', position: 2 }),
    ])
    getMock.mockResolvedValue(detail({ title: 'Normal task' }))
    updateMock.mockResolvedValue(workItem({ title: 'Normal task', priority: 'high' }))
    renderSection()
    await screen.findByText('Normal task')
    fireEvent.change(screen.getByLabelText(i18n.t('project.workspace.redesign.sortTasks')), { target: { value: 'priority' } })
    const titles = screen.getAllByRole('button', { name: /Open the card:/ })
    expect(titles.map((button) => button.textContent)).toEqual(['Urgent task', 'Normal task'])
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Normal task' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    fireEvent.change(screen.getByLabelText(i18n.t('project.workspace.redesign.priority')), { target: { value: 'high' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalledWith('p1', 'i1', expect.objectContaining({ priority: 'high' })))
  })

  it('swaps persisted positions using two PATCH requests', async () => {
    const first = workItem()
    const second = workItem({ id: 'i2', title: 'Task two', position: 2 })
    listMock.mockResolvedValue([first, second])
    updateMock.mockResolvedValueOnce({ ...first, position: 2 }).mockResolvedValueOnce({ ...second, position: 1 })
    renderSection()
    await screen.findByText('Task two')
    const row = screen.getByText('Task one').closest('article') as HTMLElement
    fireEvent.click(within(row).getByRole('button', { name: i18n.t('project.workspace.redesign.moveDown', { title: 'Task one' }) }))
    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(2))
    expect(updateMock.mock.calls.map((call: unknown[]) => call.slice(0, 3))).toEqual([
      ['p1', 'i1', { position: 2 }], ['p1', 'i2', { position: 1 }],
    ])
  })

  it('surfaces a partial reorder failure and reloads authoritative positions', async () => {
    const first = workItem()
    const second = workItem({ id: 'i2', title: 'Task two', position: 2 })
    listMock.mockResolvedValue([first, second])
    updateMock.mockResolvedValueOnce({ ...first, position: 2 }).mockRejectedValueOnce(new Error('Unable to save order'))
    renderSection()
    await screen.findByText('Task two')
    const row = screen.getByText('Task one').closest('article') as HTMLElement
    fireEvent.click(within(row).getByRole('button', { name: i18n.t('project.workspace.redesign.moveDown', { title: 'Task one' }) }))
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(listMock).toHaveBeenCalledTimes(2)
  })

  it('renders actual dependency layers and prefills a following task', async () => {
    listMock.mockResolvedValue([
      workItem({ title: 'Root' }),
      workItem({ id: 'i2', title: 'Branch', dependencies: ['i1'] }),
      workItem({ id: 'i3', title: 'Independent' }),
    ])
    createMock.mockResolvedValue(workItem({ id: 'new', title: 'Following', dependencies: ['i2'] }))
    renderSection()
    await screen.findByRole('button', { name: 'Open the card: Root' })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('project.workspace.redesign.view_dependencies') }))
    const roots = screen.getAllByRole('region', { name: i18n.t('project.workspace.redesign.dependencyLayer', { number: 1 }) })[0]
    const followingLayers = screen.getAllByRole('region', { name: i18n.t('project.workspace.redesign.dependencyLayer', { number: 2 }) })
    const following = followingLayers[followingLayers.length - 1]
    expect(within(roots).getByRole('button', { name: 'Open the card: Independent' })).toBeTruthy()
    expect(within(following).getByRole('button', { name: 'Open the card: Branch' })).toBeTruthy()
    fireEvent.click(within(following).getByRole('button', { name: i18n.t('project.workspace.redesign.addFollowing') }))
    expect((screen.getByRole('checkbox', { name: 'Branch' }) as HTMLInputElement).checked).toBe(true)
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Following' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(createMock).toHaveBeenCalledWith('p1', expect.objectContaining({ dependencies: ['i2'], priority: 'normal' })))
  })

  it('opens a task selected by the parent', async () => {
    listMock.mockResolvedValue([workItem()])
    getMock.mockResolvedValue(detail())
    render(<ProjectPlanSection projectId="p1" initialItemId="i1" />)
    await screen.findByRole('dialog')
    await waitFor(() => expect(getMock).toHaveBeenCalledWith('p1', 'i1', expect.any(AbortSignal)))
  })

  it('navigates from a task card to its prerequisite', async () => {
    const prerequisite = workItem({ title: 'Prerequisite' })
    const dependent = workItem({ id: 'i2', title: 'Dependent', dependencies: ['i1'] })
    listMock.mockResolvedValue([prerequisite, dependent])
    getMock.mockImplementation((_project: string, id: string) => Promise.resolve(
      detail(id === 'i1' ? prerequisite : dependent),
    ))
    renderSection()
    fireEvent.click(await screen.findByRole('button', { name: 'Open the card: Dependent' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Prerequisite' }))
    await waitFor(() => expect(getMock).toHaveBeenCalledWith('p1', 'i1', expect.any(AbortSignal)))
    await waitFor(() => expect(screen.getByRole('dialog').getAttribute('aria-labelledby')).toBeTruthy())
    expect(within(screen.getByRole('dialog')).getByRole('heading', { name: 'Prerequisite' })).toBeTruthy()
  })

  it('shows dependency validation errors instead of closing the form', async () => {
    listMock.mockResolvedValue([workItem()])
    createMock.mockRejectedValue(new Error('Dependency cycle is not allowed'))
    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'New task' }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'New task' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'Task one' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    const dialog = screen.getByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toBeTruthy()
    expect(createMock).toHaveBeenCalledWith('p1', expect.objectContaining({ dependencies: ['i1'] }))
  })

  it('uses the project-specific team title for assignee labels', async () => {
    listMock.mockResolvedValue([workItem({ assignee_kind: 'agent', assignee_ref: 'curator' })])
    teamMock.mockResolvedValue({ members: [member({ project_title: 'Project editor' })] })
    renderSection()
    await screen.findByText('Task one')
    expect(screen.getByRole('option', { name: 'Project editor' })).toBeTruthy()
    const row = screen.getByText('Task one').closest('article') as HTMLElement
    expect(within(row).getByText('Project editor')).toBeTruthy()
  })

  it('retains every existing material role when adding a new input file', async () => {
    const item = workItem({ materials: [
      { file_id: 'old', name: 'Existing file', path: 'old', role: 'source', material_kind: 'source' },
      { file_id: 'old', name: 'Existing file', path: 'old', role: 'output', material_kind: 'source' },
    ] })
    listMock.mockResolvedValue([item])
    getMock.mockResolvedValue(detail(item))
    materialsMock.mockResolvedValue({ ...EMPTY_MATERIALS, source: [
      { id: 'old', name: 'Existing file' }, { id: 'new', name: 'New input file' },
    ] })
    updateMock.mockResolvedValue(item)
    renderSection()
    fireEvent.click(await screen.findByRole('button', { name: 'Open the card: Task one' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'New input file' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalledWith('p1', 'i1', expect.objectContaining({
      materials: [
        { file_id: 'old', role: 'source' }, { file_id: 'old', role: 'output' },
        { file_id: 'new', role: 'input' },
      ],
    })))
  })

  it('removes all roles of a deselected file without changing retained roles', async () => {
    const item = workItem({ materials: [
      { file_id: 'old', name: 'Remove file', path: 'old', role: 'source', material_kind: 'source' },
      { file_id: 'old', name: 'Remove file', path: 'old', role: 'output', material_kind: 'source' },
      { file_id: 'keep', name: 'Keep file', path: 'keep', role: 'output', material_kind: 'result' },
    ] })
    listMock.mockResolvedValue([item])
    getMock.mockResolvedValue(detail(item))
    materialsMock.mockResolvedValue({ ...EMPTY_MATERIALS, source: [
      { id: 'old', name: 'Remove file' }, { id: 'keep', name: 'Keep file' },
    ] })
    updateMock.mockResolvedValue(item)
    renderSection()
    fireEvent.click(await screen.findByRole('button', { name: 'Open the card: Task one' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Remove file' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalledWith('p1', 'i1', expect.objectContaining({
      materials: [{ file_id: 'keep', role: 'output' }],
    })))
  })

  it('lets the owner clear missing dependency ids in the edit form', async () => {
    const item = workItem({ dependencies: ['deleted-task'] })
    listMock.mockResolvedValue([item])
    getMock.mockResolvedValue(detail(item))
    updateMock.mockResolvedValue({ ...item, dependencies: [] })
    renderSection()
    fireEvent.click(await screen.findByRole('button', { name: 'Open the card: Task one' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    const checkbox = screen.getByRole('checkbox', { name: new RegExp(i18n.t('project.workspace.redesign.missingDependency')) })
    expect((checkbox as HTMLInputElement).checked).toBe(true)
    fireEvent.click(checkbox)
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalledWith('p1', 'i1', expect.objectContaining({ dependencies: [] })))
  })

  it('runs a task with an AI assignee via runWorkItem', async () => {
    listMock.mockResolvedValue([
      workItem({
        id: 'i1',
        title: 'Task one',
        status: 'ready',
        assignee_kind: 'agent',
        assignee_ref: 'curator',
      }),
    ])
    getMock.mockResolvedValue(
      detail({
        id: 'i1',
        title: 'Task one',
        status: 'ready',
        assignee_kind: 'agent',
        assignee_ref: 'curator',
      }),
    )
    runMock.mockResolvedValue({ queue_item_id: 'q1', run_id: null, status: 'queued' })

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Run' }))
    await waitFor(() => expect(runMock).toHaveBeenCalledWith('p1', 'i1'))
  })

  it('disables Run when the task has no AI assignee', async () => {
    listMock.mockResolvedValue([workItem({ id: 'i1', title: 'Task one', status: 'ready' })])
    getMock.mockResolvedValue(detail({ id: 'i1', title: 'Task one', status: 'ready' }))

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    const runButton = (await screen.findByRole('button', { name: 'Run' })) as HTMLButtonElement
    expect(runButton.disabled).toBe(true)
    fireEvent.click(runButton)
    expect(runMock).not.toHaveBeenCalled()
  })

  it('cancels an active run via cancelWorkItem', async () => {
    const running = workItem({
      id: 'i1',
      title: 'Task one',
      status: 'in_progress',
      hold: 'none',
      assignee_kind: 'agent',
      assignee_ref: 'curator',
    })
    listMock.mockResolvedValue([running])
    const runningDetail = detail({ ...running })
    getMock.mockResolvedValue(runningDetail)
    cancelMock.mockResolvedValue({ cancelled: true })

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }))
    await waitFor(() => expect(cancelMock).toHaveBeenCalledWith('p1', 'i1'))
  })

  it('shows Review after a run completes (polls getWorkItem)', async () => {
    listMock.mockResolvedValue([
      workItem({
        id: 'i1',
        title: 'Task one',
        status: 'ready',
        assignee_kind: 'agent',
        assignee_ref: 'curator',
      }),
    ])
    getMock
      .mockResolvedValueOnce(
        detail({
          id: 'i1',
          title: 'Task one',
          status: 'ready',
          assignee_kind: 'agent',
          assignee_ref: 'curator',
        }),
      )
      .mockResolvedValue(
        detail({
          id: 'i1',
          title: 'Task one',
          status: 'review',
          assignee_kind: 'agent',
          assignee_ref: 'curator',
        }),
      )
    runMock.mockResolvedValue({ queue_item_id: 'q1', run_id: null, status: 'queued' })

    renderSection()
    await screen.findByText('Task one')
    fireEvent.click(screen.getByRole('button', { name: 'Open the card: Task one' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Run' }))

    await waitFor(() => {
      const select = document.getElementById('work-item-card-status') as HTMLSelectElement | null
      expect(select?.value).toBe('review')
    })
  })
})
