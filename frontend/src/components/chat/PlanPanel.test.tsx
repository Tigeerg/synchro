// @vitest-environment jsdom
import { render, screen, fireEvent } from '@testing-library/react'
import { beforeAll, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import type { PlanStep } from '../../api/types'
import { PlanPanel } from './PlanPanel'

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

const steps: PlanStep[] = [
  { text: 'Collect data', status: 'done' },
  { text: 'Build a chart', status: 'in_progress' },
  { text: 'Summarize table', status: 'pending' },
]

describe('PlanPanel', () => {
  it('renders nothing without steps', () => {
    const { container } = render(<PlanPanel steps={[]} />)
    expect(container.textContent).toBe('')
  })

  it('shows title and progress', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Plan of steps')).toBeTruthy()
    expect(screen.getByText('1 of 3')).toBeTruthy()
  })

  it('lists every step with its text', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Collect data')).toBeTruthy()
    expect(screen.getByText('Build a chart')).toBeTruthy()
    expect(screen.getByText('Summarize table')).toBeTruthy()
  })

  it('collapses on click', () => {
    render(<PlanPanel steps={steps} />)
    expect(screen.getByText('Collect data')).toBeTruthy()
    fireEvent.click(screen.getByRole('button'))
    expect(screen.queryByText('Collect data')).toBeNull()
  })
})