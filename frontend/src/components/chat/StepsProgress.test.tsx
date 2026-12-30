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

  it('is collapsed by default and opens on click', () => {
    render(<StepsProgress tools={tools} running={false} />)
    expect(screen.getByText('Progress')).toBeDefined()
    expect(screen.getByText('1 step')).toBeDefined()
    const button = screen.getByRole('button', { expanded: false })
    const list = document.getElementById('stream-progress-list')
    expect(list?.hasAttribute('hidden')).toBe(true)
    fireEvent.click(button)
    expect(button.getAttribute('aria-expanded')).toBe('true')
    expect(list?.hasAttribute('hidden')).toBe(false)
    expect(within(list as HTMLElement).getByText('Searching the web')).toBeDefined()
    expect(within(list as HTMLElement).getByText('Done')).toBeDefined()
    expect(within(list as HTMLElement).getByText(/3 results/)).toBeDefined()
  })

  it('shows the active action and its query in the compact header', () => {
    const runningTools: StreamToolEvent[] = [
      event({
        skill: 'web_search',
        phase: 'start',
        status: 'running',
        action: 'aftermarket seatbelt interlock',
      }),
    ]
    render(<StepsProgress tools={runningTools} running />)
    expect(screen.getByText('Searching the web: aftermarket seatbelt interlock')).toBeDefined()
  })

  it('shows an error status for failed steps', () => {
    const failed: StreamToolEvent[] = [event({ skill: 'web_search', phase: 'done', status: 'error' })]
    render(<StepsProgress tools={failed} running={false} />)
    fireEvent.click(screen.getByRole('button'))
    expect(within(screen.getByRole('list')).getByText('Error')).toBeDefined()
  })

  it('marks run_python steps with a sandbox badge', () => {
    const sandbox: StreamToolEvent[] = [
      event({ skill: 'run_python', phase: 'done', status: 'ok', summary: 'exit 0' }),
    ]
    render(<StepsProgress tools={sandbox} running={false} />)
    fireEvent.click(screen.getByRole('button'))
    expect(within(screen.getByRole('list')).getByText('sandbox')).toBeDefined()
    expect(within(screen.getByRole('list')).getByText('Running code')).toBeDefined()
  })

  it('renders the sandbox stdout detail for run_python steps', () => {
    const sandbox: StreamToolEvent[] = [
      event({ skill: 'run_python', phase: 'done', status: 'ok', summary: 'exit 0', detail: '42' }),
    ]
    render(<StepsProgress tools={sandbox} running={false} />)
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByText('42')).toBeDefined()
  })

  it('keeps reasoning inside the collapsed panel and shows it on expand', () => {
    const { container } = render(
      <StepsProgress tools={[]} reasoning="Let me search vendors." running />,
    )
    expect(screen.getByText('Thinking…')).toBeDefined()
    const list = document.getElementById('stream-progress-list')
    expect(list?.hasAttribute('hidden')).toBe(true)
    fireEvent.click(screen.getByRole('button'))
    expect(list?.hasAttribute('hidden')).toBe(false)
    expect(screen.getByText('Reasoning')).toBeDefined()
    expect(container.textContent).toContain('Let me search vendors.')
  })
})
