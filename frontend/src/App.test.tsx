// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from './i18n'
import { App } from './App'

vi.mock('./auth/AuthContext', () => ({
  useAuth: () => ({
    status: 'authenticated',
    user: { id: 'u1', is_owner: true, email: 'owner@test.dev', display_name: 'Owner' },
    logout: vi.fn(),
  }),
}))

// Heavy shell chrome is not needed for routing assertions.
vi.mock('./components/layout/Sidebar', () => ({ Sidebar: () => null }))
vi.mock('./components/layout/OfflineBanner', () => ({ OfflineBanner: () => null }))
vi.mock('./workspace/WorkspaceContext', () => ({
  WorkspaceProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

// Render a lightweight real AdminPanelPage so we can observe the redirect target and its `?tab=`.
function AdminPanelStub(): JSX.Element {
  const location = useLocation()
  return <div data-testid="admin-panel">ADMIN-PANEL{location.search}</div>
}
vi.mock('./pages/AdminPanelPage', () => ({
  AdminPanelPage: () => <AdminPanelStub />,
}))

beforeEach(async () => {
  await i18n.changeLanguage('en')
})

function renderAt(entry: string): void {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  )
}

describe('admin routing', () => {
  it('renders the admin panel at /admin', async () => {
    renderAt('/admin')
    expect(await screen.findByTestId('admin-panel')).toBeTruthy()
  })

  it('redirects the old /admin/analytics route to the analytics tab', async () => {
    renderAt('/admin/analytics')
    const panel = await screen.findByTestId('admin-panel')
    expect(panel.textContent).toContain('tab=analytics')
  })

  it('redirects the old /admin/diagnostics route to the server tab', async () => {
    renderAt('/admin/diagnostics')
    const panel = await screen.findByTestId('admin-panel')
    expect(panel.textContent).toContain('tab=server')
  })
})
