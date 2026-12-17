// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { WorkItem } from '../../api/types'
import { ProjectWorkspaceOverviewSection } from './ProjectWorkspaceOverview'

const { overview, listWorkItems } = vi.hoisted(() => ({ overview: vi.fn(), listWorkItems: vi.fn() }))
vi.mock('../../api/endpoints', () => ({ projectWorkspaceApi: { overview, listWorkItems } }))

function task(id: string, status = 'proposed', dependencies: string[] = []): WorkItem {
  return { id, project_id: 'p1', title: id, goal: null, expected_result: null, status, hold: 'none',
    assignee_kind: 'agent', assignee_ref: 'editor', reviewer_kind: null, reviewer_ref: null,
    position: 0, dependencies, materials: [], result_summary: null, result_file_id: null,
    run_id: null, created_at: '', updated_at: '' }
}

describe('project dashboard actions', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    overview.mockResolvedValue({ goal: 'One clear manual', now: [], next: [], needs_decision: [], blocked: [], stage: 1, total: 8, last_decisions: [], last_results: [] })
    listWorkItems.mockReset()
  })
  it('opens the recommended proposal instead of pretending it is a current stage', async () => {
    listWorkItems.mockResolvedValue([task('Inventory'), task('Rewrite', 'proposed', ['Inventory'])])
    const open = vi.fn()
    const plan = vi.fn()
    render(<ProjectWorkspaceOverviewSection projectId="p1" onOpenTask={open} onOpenPlan={plan} />)
    await screen.findByText('Start here')
    fireEvent.click(screen.getByRole('button', { name: 'Inventory' }))
    expect(open).toHaveBeenCalledWith('Inventory')
    expect(screen.queryByText(/Current stage/)).toBeNull()
    expect(screen.getByText('Accepted tasks: 0 of 2')).toBeTruthy()
    const dashboard = screen.getByRole('progressbar', { name: 'Accepted tasks' }).parentElement as HTMLElement
    fireEvent.click(within(dashboard).getByRole('button', { name: 'Open full plan' }))
    expect(plan).toHaveBeenCalledOnce()
  })
  it('shows disjoint actionable lanes and does not call proposals decisions', async () => {
    listWorkItems.mockResolvedValue([task('Done', 'accepted'), task('Running', 'in_progress'), task('Ready', 'ready', ['Done']), task('Review', 'review'), task('Proposal'), task('Blocked', 'ready', ['Running'])])
    const chat = vi.fn()
    render(<ProjectWorkspaceOverviewSection projectId="p1" onOpenChat={chat} />)
    const heading = await screen.findByRole('heading', { name: /Needs your decision/ })
    const lane = heading.closest('section') as HTMLElement
    expect(within(lane).getByRole('button', { name: /Review.*Open task/ })).toBeTruthy()
    expect(within(lane).queryByText('Proposal')).toBeNull()
    expect(screen.getAllByText('Running')).toHaveLength(1)
    expect(screen.getByText('Ready')).toBeTruthy()
    expect(screen.getByText('Tasks waiting for prerequisite results: 1')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Discussions' }))
    expect(chat).toHaveBeenCalledOnce()
  })
  it('keeps failed tasks visible and never recommends a held proposal', async () => {
    listWorkItems.mockResolvedValue([{ ...task('Failed', 'in_progress'), hold: 'error' }, { ...task('Held'), hold: 'blocked' }])
    render(<ProjectWorkspaceOverviewSection projectId="p1" />)
    expect(await screen.findByText('Blockers and errors: 2')).toBeTruthy()
    expect(screen.getByText('Failed')).toBeTruthy()
    expect(screen.getByText('Error')).toBeTruthy()
    expect(screen.queryByText('Start here')).toBeNull()
  })
})
