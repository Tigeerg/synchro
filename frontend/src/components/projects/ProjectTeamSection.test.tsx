// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { TeamMember } from '../../api/types'
import { ProjectTeamSection } from './ProjectTeamSection'

const { team, listWorkItems, updateTeamMember, listSkills } = vi.hoisted(() => ({
  team: vi.fn(), listWorkItems: vi.fn(), updateTeamMember: vi.fn(), listSkills: vi.fn(),
}))
vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: { team, listWorkItems, updateTeamMember },
  skillsApi: { list: listSkills },
}))
const agent: TeamMember = { kind: 'agent', ref: 'documentalist', name: 'Writer', project_title: 'Project editor',
  responsibility: 'Simplifies the manual', model: 'test-model', skills: ['read_file', 'list_presets'],
  project_skills: ['read_file'], reports_to: 'owner', hands_off_to: null, reviews: null, active_items: 0, state: 'idle' }
const owner: TeamMember = { ...agent, kind: 'human', ref: 'owner', name: 'Owner local', project_title: null, skills: [], project_skills: [], reports_to: null }

describe('ProjectTeamSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    team.mockResolvedValue({ members: [agent, owner], human_invites_available: false })
    listWorkItems.mockResolvedValue([])
    listSkills.mockResolvedValue({ items: [
      { key: 'read_file', name: 'Read documents', description: 'Read the source text', danger: 'safe', input_schema: {} },
      { key: 'list_presets', name: 'List presets', description: 'Catalog maintenance', danger: 'safe', input_schema: {} },
    ] })
    updateTeamMember.mockReset()
  })
  it('draws configured reporting lines and only project-relevant human-readable capabilities', async () => {
    render(<ProjectTeamSection projectId="p1" />)
    await screen.findByText('Read documents')
    expect(screen.queryByText('read_file')).toBeNull()
    expect(screen.queryByText('List presets')).toBeNull()
    expect(screen.queryByText('list_presets')).toBeNull()
    expect(screen.getByText('Read the source text')).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Reporting structure' })).toBeTruthy()
    expect(screen.queryByText('Reporting line not configured')).toBeNull()
  })
  it('saves project role settings without granting permissions', async () => {
    updateTeamMember.mockResolvedValue(agent)
    render(<ProjectTeamSection projectId="p1" />)
    await screen.findByText('Read documents')
    fireEvent.click(screen.getAllByRole('button', { name: 'Configure project role' })[0])
    fireEvent.change(screen.getByLabelText('Role name in this project'), { target: { value: 'Technical editor' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateTeamMember).toHaveBeenCalledWith('p1', 'documentalist', expect.objectContaining({
      project_title: 'Technical editor', reports_to: 'owner', project_skills: ['read_file'],
    })))
  })
})
