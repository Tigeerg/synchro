// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { AdminPanelPage } from './AdminPanelPage'

const { useAuthMock } = vi.hoisted(() => ({
  useAuthMock: vi.fn(() => ({
    user: { is_owner: true, email: 'owner@test.dev', display_name: 'Owner' },
    logout: vi.fn(),
  })),
}))

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => useAuthMock(),
}))

vi.mock('../components/layout/ShellContext', () => ({
  useShell: () => ({ openSidebar: vi.fn() }),
}))

vi.mock('../components/admin/AdminOverviewView', () => ({
  AdminOverviewView: () => <div>OVERVIEW-VIEW</div>,
}))
vi.mock('../components/admin/AdminAnalyticsView', () => ({
  AdminAnalyticsView: () => <div>ANALYTICS-VIEW</div>,
}))
vi.mock('../components/admin/AdminDiagnosticsView', () => ({
  AdminDiagnosticsView: () => <div>SERVER-VIEW</div>,
}))
vi.mock('../components/admin/AdminInvitesView', () => ({
  AdminInvitesView: () => <div>INVITES-VIEW</div>,
}))
vi.mock('../components/admin/AdminPlatformKeysView', () => ({
  AdminPlatformKeysView: () => <div>KEYS-VIEW</div>,
}))
vi.mock('../components/admin/AdminSettingsView', () => ({
  AdminSettingsView: () => <div>SETTINGS-VIEW</div>,
}))
vi.mock('../components/admin/AdminAuditView', () => ({
  AdminAuditView: () => <div>AUDIT-VIEW</div>,
}))
vi.mock('../components/admin/AdminUsersView', () => ({
  AdminUsersView: () => <div>USERS-VIEW</div>,
}))

const TAB_LABELS = ['Overview', 'Analytics', 'Server', 'Users', 'Platform keys', 'Invites', 'Settings', 'Audit']

function Harness({ entry = '/admin' }: { entry?: string }): JSX.Element {
  return (
    <MemoryRouter initialEntries={[entry]}>
      <AdminPanelPage />
      <LocationProbe />
    </MemoryRouter>
  )
}

function LocationProbe(): JSX.Element {
  const location = useLocation()
  return <div data-testid="location">{location.search}</div>
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  useAuthMock.mockImplementation(() => ({
    user: { is_owner: true, email: 'owner@test.dev', display_name: 'Owner' },
    logout: vi.fn(),
  }))
})

describe('AdminPanelPage', () => {
  it('renders all top-level tabs with Overview active by default', () => {
    render(<Harness />)
    expect(screen.getByRole('tablist', { name: 'Admin panel sections' })).toBeTruthy()
    for (const label of TAB_LABELS) {
      expect(screen.getByRole('tab', { name: label })).toBeTruthy()
    }
    expect(screen.getByRole('tab', { name: 'Overview' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('OVERVIEW-VIEW')).toBeTruthy()
  })

  it('uses the tab from the URL when present', () => {
    render(<Harness entry="/admin?tab=server" />)
    expect(screen.getByRole('tab', { name: 'Server' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('SERVER-VIEW')).toBeTruthy()
  })

  it('switching a tab updates the visible view and the URL', () => {
    render(<Harness />)

    fireEvent.click(screen.getByRole('tab', { name: 'Server' }))
    expect(screen.getByText('SERVER-VIEW')).toBeTruthy()
    expect(screen.queryByText('OVERVIEW-VIEW')).toBeNull()
    expect(screen.getByTestId('location').textContent).toContain('tab=server')

    fireEvent.click(screen.getByRole('tab', { name: 'Analytics' }))
    expect(screen.getByText('ANALYTICS-VIEW')).toBeTruthy()
    expect(screen.getByTestId('location').textContent).toContain('tab=analytics')
  })

  it('renders the settings view for the settings tab', () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole('tab', { name: 'Settings' }))
    expect(screen.getByRole('tab', { name: 'Settings' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('SETTINGS-VIEW')).toBeTruthy()
    expect(screen.queryByText('OVERVIEW-VIEW')).toBeNull()
  })

  it('renders the audit view for the audit tab', () => {
    render(<Harness entry="/admin?tab=audit" />)
    expect(screen.getByRole('tab', { name: 'Audit' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('AUDIT-VIEW')).toBeTruthy()
  })

  it('renders the invites view for the invites tab', () => {
    render(<Harness entry="/admin?tab=invites" />)
    expect(screen.getByRole('tab', { name: 'Invites' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('INVITES-VIEW')).toBeTruthy()
  })

  it('renders the platform keys view for the keys tab', () => {
    render(<Harness entry="/admin?tab=keys" />)
    expect(screen.getByRole('tab', { name: 'Platform keys' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('KEYS-VIEW')).toBeTruthy()
  })

  it('renders the users view for the users tab', () => {
    render(<Harness entry="/admin?tab=users" />)
    expect(screen.getByRole('tab', { name: 'Users' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('USERS-VIEW')).toBeTruthy()
  })

  it('hides the panel for non-owners', () => {
    useAuthMock.mockImplementation(() => ({
      user: { is_owner: false, email: 'user@test.dev', display_name: 'User' },
      logout: vi.fn(),
    }))
    render(<Harness />)
    expect(screen.getByText('Access restricted')).toBeTruthy()
    expect(screen.queryByRole('tablist')).toBeNull()
  })
})
