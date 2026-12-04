// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { TeamMember } from '../../api/types'
import { ProjectTeamSection } from './ProjectTeamSection'

const teamMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: {
    team: (...args: unknown[]) => teamMock(...args),
  },
}))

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

describe('ProjectTeamSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    teamMock.mockReset()
  })

  it('renders a card per team member', async () => {
    teamMock.mockResolvedValue({
      members: [
        member({
          name: 'Coordinator',
          responsibility: 'Plans the work',
          model: 'gpt-oss-20b',
          skills: ['list_presets'],
          hands_off_to: 'Editor',
          reviews: 'Task one',
          active_items: 2,
        }),
        member({ kind: 'human', ref: 'owner', name: 'Owner', responsibility: 'Approves' }),
      ],
      human_invites_available: false,
    })

    render(<ProjectTeamSection projectId="p1" />)

    await screen.findByText('Coordinator')
    expect(screen.getByText('Owner')).toBeTruthy()
    expect(screen.getByText('AI')).toBeTruthy()
    expect(screen.getByText('Human')).toBeTruthy()
    expect(screen.getByText(/Plans the work/)).toBeTruthy()
    expect(screen.getByText(/gpt-oss-20b/)).toBeTruthy()
    expect(screen.getByText('list_presets')).toBeTruthy()
    expect(screen.getByText(/Active tasks: 2/)).toBeTruthy()
    expect(screen.getByText('Inviting people will come later.')).toBeTruthy()
  })
})
