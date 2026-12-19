// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flowApi, projectsApi } from '../../api/endpoints'
import type { Agent, Conversation, Project, ProjectDetail } from '../../api/types'
import i18n from '../../i18n'
import { PromoteToProjectDialog } from './PromoteToProjectDialog'

vi.mock('../../api/endpoints', () => ({
  flowApi: { promote: vi.fn() },
  projectsApi: { list: vi.fn(), get: vi.fn() },
}))
vi.mock('react-router-dom', () => ({ useNavigate: () => vi.fn() }))
vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ refreshConversations: () => Promise.resolve() }),
}))

function createdConversation(): Conversation {
  return {
    id: 'created-1',
    title: 'New chat',
    mode: 'standard',
    model: 'gpt-oss-20b',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 0,
    project_id: 'p1',
    agent_key: 'a1',
    preset_key: null,
    project_name: 'Project',
    provider_profile_id: null,
    style: null,
    image_model: null,
    research_mode: false,
    plan_mode: false,
    critic_mode: false,
    created_at: '',
    updated_at: '',
  }
}

const project: Project = {
  id: 'p1',
  name: 'Project One',
  description: null,
  color: null,
  mode: 'files',
  preset_key: 'preset-1',
  default_agent_key: 'a1',
  agent_keys: ['a1'],
  provider_profile_id: null,
  conversation_count: 0,
  created_at: '',
  updated_at: '',
}

const agent: Agent = {
  key: 'a1',
  name: 'Analyst',
  description: '',
  model_tier: 'analysis',
  skills: [],
}

const detail: ProjectDetail = {
  ...project,
  preset: { key: 'preset-1', name: 'Preset', description: '', default_agent_keys: ['a1'] },
  agents: [agent],
  provider: null,
}

const promoteMock = vi.mocked(flowApi.promote)
const listMock = vi.mocked(projectsApi.list)
const getMock = vi.mocked(projectsApi.get)

describe('PromoteToProjectDialog message transfer', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    vi.clearAllMocks()
    listMock.mockResolvedValue({ items: [project] } as never)
    getMock.mockResolvedValue(detail as never)
    promoteMock.mockResolvedValue(createdConversation() as never)
  })

  it('passes message_id to flowApi.promote when a message is selected', async () => {
    render(
      <PromoteToProjectDialog
        open
        conversationId="flow-1"
        messageId="msg-9"
        onClose={() => {}}
      />,
    )

    await screen.findByRole('option', { name: 'Analyst' })
    const submit = screen.getByRole('button', { name: 'Move' })
    expect((submit as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(submit)

    await waitFor(() => {
      expect(promoteMock).toHaveBeenCalledWith('flow-1', {
        project_id: 'p1',
        agent_key: 'a1',
        message_id: 'msg-9',
      })
    })
  })

  it('does not include message_id when absent (last exchange)', async () => {
    render(<PromoteToProjectDialog open conversationId="flow-1" onClose={() => {}} />)

    await screen.findByRole('option', { name: 'Analyst' })
    const submit = screen.getByRole('button', { name: 'Move' })
    expect((submit as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(submit)

    await waitFor(() => {
      expect(promoteMock).toHaveBeenCalledWith('flow-1', {
        project_id: 'p1',
        agent_key: 'a1',
      })
    })
  })
})