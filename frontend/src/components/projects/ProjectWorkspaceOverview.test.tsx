// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ProjectWorkspaceOverviewSection } from './ProjectWorkspaceOverview'

const overviewMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: {
    overview: (...args: unknown[]) => overviewMock(...args),
  },
}))

describe('ProjectWorkspaceOverviewSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    overviewMock.mockReset()
  })

  it('renders the computed sections from the overview payload', async () => {
    overviewMock.mockResolvedValue({
      goal: 'One clear manual',
      description: 'Bring the docs to one structure',
      now: [{ id: 'i1', title: 'Review §3.2', status: 'review' }],
      next: [{ id: 'i2', title: 'Agree on the structure', status: 'ready' }],
      needs_decision: [{ id: 'i3', title: 'Approve the structure', status: 'proposed' }],
      blocked: [{ id: 'i4', title: 'Schemas for §3', status: 'proposed' }],
      stage: 3,
      total: 8,
      last_decisions: ['A1: structure agreed'],
      last_results: ['§3.1 reworked and accepted'],
    })

    render(<ProjectWorkspaceOverviewSection projectId="p1" />)

    await screen.findByText('Project overview')
    expect(screen.getByText(/One clear manual/)).toBeTruthy()
    expect(screen.getByText('Review §3.2')).toBeTruthy()
    expect(screen.getByText('Agree on the structure')).toBeTruthy()
    expect(screen.getByText('Approve the structure')).toBeTruthy()
    expect(screen.getByText('Schemas for §3')).toBeTruthy()
    expect(screen.getByText(/Current stage: 3 of 8/)).toBeTruthy()
    expect(screen.getByText('A1: structure agreed')).toBeTruthy()
    expect(screen.getByText('§3.1 reworked and accepted')).toBeTruthy()
    expect(overviewMock).toHaveBeenCalledWith('p1', expect.anything())
  })
})
