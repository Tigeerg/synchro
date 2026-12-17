// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ToolPermission } from '../../api/types'
import { ProjectPermissionsSection } from './ProjectPermissionsSection'

const permissionsMock = vi.fn()
const setPermissionMock = vi.fn()
const revokePermissionMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectsApi: {
    permissions: (...args: unknown[]) => permissionsMock(...args),
    setPermission: (...args: unknown[]) => setPermissionMock(...args),
    revokePermission: (...args: unknown[]) => revokePermissionMock(...args),
  },
}))

// The section reads tool-key suggestions from the workspace; empty is enough
// for the CRUD flow under test.
vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ skills: [
    { key: 'run_python', name: 'Run calculations', description: 'Run code safely' },
    { key: 'web_search', name: 'Search the web', description: 'Find sources' },
  ] }),
}))

function permission(overrides: Partial<ToolPermission> = {}): ToolPermission {
  return {
    id: 'perm-1',
    skill_key: 'run_python',
    resource_pattern: 'src',
    decision: 'allow',
    created_at: '2026-12-01T00:00:00Z',
    revoked_at: null,
    ...overrides,
  }
}

function renderSection(projectId = 'p1'): ReturnType<typeof render> {
  return render(<ProjectPermissionsSection projectId={projectId} />)
}

describe('ProjectPermissionsSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    permissionsMock.mockReset()
    setPermissionMock.mockReset()
    revokePermissionMock.mockReset()
  })

  it('loads and renders the active permissions', async () => {
    permissionsMock.mockResolvedValue([
      permission(),
      permission({ id: 'perm-2', skill_key: 'web_search', resource_pattern: '', decision: 'ask' }),
    ])
    renderSection()
    await screen.findByText('Run calculations', { selector: 'p' })
    expect(permissionsMock).toHaveBeenCalledWith('p1', expect.anything())
    expect(screen.getByText('Search the web', { selector: 'p' })).toBeTruthy()
    expect(screen.getByText('src')).toBeTruthy()
    expect(screen.getByText('All resources')).toBeTruthy()
    const list = screen.getByRole('list')
    expect(within(list).getByText('Allow')).toBeTruthy()
    expect(within(list).getByText('Ask')).toBeTruthy()
  })

  it('shows the empty state when there are no permissions', async () => {
    permissionsMock.mockResolvedValue([])
    renderSection()
    await screen.findByText('No permissions yet')
    expect(screen.queryByText('run_python')).toBeNull()
  })

  it('shows an error and retries', async () => {
    permissionsMock.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce([])
    renderSection()
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Could not load the permissions.')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(permissionsMock).toHaveBeenCalledTimes(2))
    await screen.findByText('No permissions yet')
  })

  it('adds a permission and reloads the list', async () => {
    permissionsMock.mockResolvedValueOnce([]).mockResolvedValueOnce([permission()])
    setPermissionMock.mockResolvedValue(permission())
    renderSection()
    await screen.findByText('No permissions yet')

    fireEvent.change(screen.getByLabelText('Tool'), { target: { value: 'run_python' } })
    fireEvent.change(screen.getByLabelText('Resource (optional)'), { target: { value: 'src' } })
    fireEvent.change(screen.getByLabelText('Decision'), { target: { value: 'deny' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))

    await waitFor(() => expect(setPermissionMock).toHaveBeenCalledTimes(1))
    expect(setPermissionMock).toHaveBeenCalledWith('p1', {
      skill_key: 'run_python',
      resource_pattern: 'src',
      decision: 'deny',
    })
    await screen.findByText('Run calculations', { selector: 'p' })
    expect(permissionsMock).toHaveBeenCalledTimes(2)
  })

  it('requires a tool key', async () => {
    permissionsMock.mockResolvedValue([])
    renderSection()
    await screen.findByText('No permissions yet')
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    await screen.findByText('Enter the tool key.')
    expect(setPermissionMock).not.toHaveBeenCalled()
  })

  it('revokes a permission and reloads the list', async () => {
    permissionsMock.mockResolvedValueOnce([permission()]).mockResolvedValueOnce([])
    revokePermissionMock.mockResolvedValue(undefined)
    renderSection()
    await screen.findByText('Run calculations', { selector: 'p' })

    fireEvent.click(
      screen.getByRole('button', { name: 'Revoke the permission for “Run calculations”' }),
    )

    await waitFor(() => expect(revokePermissionMock).toHaveBeenCalledTimes(1))
    expect(revokePermissionMock).toHaveBeenCalledWith('p1', 'run_python', 'src')
    await screen.findByText('No permissions yet')
    expect(permissionsMock).toHaveBeenCalledTimes(2)
  })
})
