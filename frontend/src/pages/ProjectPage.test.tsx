// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { ProjectPage } from './ProjectPage'

const configMock = vi.fn()

vi.mock('../api/endpoints', () => ({
  conversationsApi: { create: vi.fn() },
  projectsApi: { remove: vi.fn() },
  projectWorkspaceApi: { config: (...args: unknown[]) => configMock(...args) },
}))

vi.mock('../hooks/useProject', () => ({
  useProject: () => ({
    project: {
      id: 'p1',
      name: 'Doc project',
      description: 'Rewriting the manual',
      color: null,
      mode: 'files',
      instructions: null,
      preset_key: null,
      default_agent_key: 'curator',
      agent_keys: [],
      provider_profile_id: null,
      agent_models: {},
      conversation_count: 0,
      created_at: '2026-12-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
      preset: null,
      agents: [],
      provider: null,
    },
    loading: false,
    error: null,
    reload: vi.fn(),
    apply: vi.fn(),
  }),
}))

vi.mock('../hooks/useConversations', () => ({
  EMPTY_FILTERS: {},
  useConversations: () => ({
    items: [],
    total: 0,
    loading: false,
    error: null,
    refresh: vi.fn(),
    hasMore: false,
    loadMore: vi.fn(),
  }),
}))

vi.mock('../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({
    defaultModel: null,
    refreshConversations: vi.fn(),
    presets: [],
    agents: [],
    providerProfiles: [],
    models: [],
  }),
}))

vi.mock('../components/layout/ShellContext', () => ({
  useShell: () => ({ openSidebar: vi.fn() }),
}))

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useParams: () => ({ projectId: 'p1' }),
    useNavigate: () => vi.fn(),
    Link: ({ children }: { children?: ReactNode }) => <span>{children}</span>,
  }
})

vi.mock('../components/projects/ProjectWorkspaceOverview', () => ({
  ProjectWorkspaceOverviewSection: () => <div data-testid="ws-overview" />,
}))
vi.mock('../components/projects/ProjectPlanSection', () => ({
  ProjectPlanSection: () => <div data-testid="ws-plan" />,
}))
vi.mock('../components/projects/ProjectMaterialsSection', () => ({
  ProjectMaterialsSection: () => <div data-testid="ws-materials" />,
}))
vi.mock('../components/projects/ProjectTeamSection', () => ({
  ProjectTeamSection: () => <div data-testid="ws-team" />,
}))
vi.mock('../components/projects/ProjectOverview', () => ({ ProjectOverview: () => null }))
vi.mock('../components/projects/ProjectMapSection', () => ({ ProjectMapSection: () => null }))
vi.mock('../components/projects/ProjectPermissionsSection', () => ({
  ProjectPermissionsSection: () => null,
}))
vi.mock('../components/projects/ProjectHooksSection', () => ({
  ProjectHooksSection: () => null,
}))
vi.mock('../components/projects/ProjectConversationsSection', () => ({
  ProjectConversationsSection: () => null,
}))
vi.mock('../components/projects/ProjectFilesManager', () => ({ ProjectFilesManager: () => null }))
vi.mock('../components/projects/ProjectFormDialog', () => ({ ProjectFormDialog: () => null }))
vi.mock('../components/projects/AddChatsToProjectDialog', () => ({
  AddChatsToProjectDialog: () => null,
}))

describe('ProjectPage workspace tabs', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    configMock.mockReset()
  })

  it('keeps the previous two tabs when the workspace is disabled', async () => {
    configMock.mockResolvedValue({ enabled: false })

    render(<ProjectPage />)
    await waitFor(() => expect(configMock).toHaveBeenCalled())

    expect(screen.getByRole('tab', { name: 'Overview' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Files' })).toBeTruthy()
    expect(screen.queryByRole('tab', { name: 'Plan' })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Materials' })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Team' })).toBeNull()
  })

  it('shows the four workspace sections when enabled', async () => {
    configMock.mockResolvedValue({ enabled: true })

    render(<ProjectPage />)

    await screen.findByRole('tab', { name: 'Plan' })
    expect(screen.getByRole('tab', { name: 'Materials' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Team' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Overview' })).toBeTruthy()
    expect(screen.getByTestId('ws-overview')).toBeTruthy()
  })
})
