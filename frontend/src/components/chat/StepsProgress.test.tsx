// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { StreamToolEvent } from '../../api/types'
import i18n from '../../i18n'
import { StepsProgress } from './StepsProgress'

vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ skills: [{ key: 'web_search', name: 'Web search' }] }),
}))

function event(overrides: Partial<StreamToolEvent> & Pick<StreamToolEvent, 'skill'>): StreamToolEvent {
  return { phase: 'done', status: 'ok', ...overrides }
}

const tools: StreamToolEvent[] = [
  event({ skill: 'web_search', phase: 'start', status: 'running' }),
  event({ skill: 'web_search', phase: 'done', status: 'ok', summary: '3 results' }),
]

describe('StepsProgress', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders nothing when there are no steps', () => {
    const { container } = render(<StepsProgress tools={[]} running={false} />)
    expect(container.firstChild).toBeNull()
  })

  it('is expanded by default so the user sees the steps in progress', () => {
    render(<StepsProgress tools={tools} running={false} />)
    expect(screen.getByText('Progress')).toBeDefined()
    expect(screen.getByText('1 step')).toBeDefined()
    const list = screen.getByRole('list')
    expect(list.hasAttribute('hidden')).toBe(false)
    expect(within(list).getByText('Web search')).toBeDefined()
    expect(within(list).getByText('Done')).toBeDefined()
    expect(within(list).getByText(/3 results/)).toBeDefined()
  })

  it('collapses on click and hides the step list', () => {
    render(<StepsProgress tools={tools} running={false} />)
    const button = screen.getByRole('button', { expanded: true })
    fireEvent.click(button)
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(document.getElementById('stream-progress-list')?.hasAttribute('hidden')).toBe(true)
  })

  it('shows a running status while a step is in progress', () => {
    const runningTools: StreamToolEvent[] = [
      event({ skill: 'web_search', phase: 'start', status: 'running' }),
    ]
    render(<StepsProgress tools={runningTools} running />)
    expect(within(screen.getByRole('button')).getByText('Running')).toBeDefined()
  })

  it('shows an error status for failed steps', () => {
    const failed: StreamToolEvent[] = [event({ skill: 'web_search', phase: 'done', status: 'error' })]
    render(<StepsProgress tools={failed} running={false} />)
    expect(within(screen.getByRole('list')).getByText('Error')).toBeDefined()
  })

  it('marks run_python steps with a sandbox badge', () => {
    const sandbox: StreamToolEvent[] = [
      event({ skill: 'run_python', phase: 'done', status: 'ok', summary: 'exit 0' }),
    ]
    render(<StepsProgress tools={sandbox} running={false} />)
    expect(within(screen.getByRole('list')).getByText('sandbox')).toBeDefined()
  })

  it('renders the sandbox stdout detail for run_python steps', () => {
    const sandbox: StreamToolEvent[] = [
      event({ skill: 'run_python', phase: 'done', status: 'ok', summary: 'exit 0', detail: '42' }),
    ]
    render(<StepsProgress tools={sandbox} running={false} />)
    expect(screen.getByText('42')).toBeDefined()
  })
})