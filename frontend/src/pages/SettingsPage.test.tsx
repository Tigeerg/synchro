// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { SettingsPage } from './SettingsPage'

vi.mock('react-router-dom', () => ({
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
  useNavigate: () => vi.fn(),
  useSearchParams: () => [new URLSearchParams(), vi.fn()],
}))

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ user: { email: 'owner@test.dev', display_name: 'Owner' }, logout: vi.fn() }),
}))

vi.mock('../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ provider: 'mock' }),
}))

vi.mock('../i18n/useAppLanguage', () => ({
  useAppLanguage: () => ({
    language: 'en',
    setLanguage: vi.fn(),
    supportedLanguages: ['ru', 'en'],
  }),
}))

vi.mock('../theme/ThemeSwitch', () => ({
  ThemeSwitch: () => <div data-testid="theme-switch" />,
}))

vi.mock('../components/layout/ShellContext', () => ({
  useShell: () => ({ openSidebar: vi.fn() }),
}))

vi.mock('../api/client', () => ({ API_BASE_URL: 'https://api.test' }))

vi.mock('../components/ui/ConfirmDialog', () => ({
  ConfirmDialog: () => null,
}))

vi.mock('../components/settings/SecuritySection', () => ({
  SecuritySection: () => <div>SECURITY-CONTENT</div>,
}))
vi.mock('../components/settings/OAuthLinks', () => ({
  OAuthLinks: () => <div>OAUTH-CONTENT</div>,
}))
vi.mock('../components/settings/ProviderProfilesSection', () => ({
  ProviderProfilesSection: () => <div>PROVIDER-PROFILES</div>,
}))
vi.mock('../components/settings/DefaultProviderSection', () => ({
  DefaultProviderSection: () => <div>DEFAULT-PROVIDER</div>,
}))
vi.mock('../components/settings/VoiceSettingsSection', () => ({
  VoiceSettingsSection: () => <div>VOICE-CONTENT</div>,
}))
vi.mock('../components/settings/DevicesSection', () => ({
  DevicesSection: () => <div>DEVICES-CONTENT</div>,
}))
vi.mock('../components/settings/UsagePanel', () => ({
  UsagePanel: () => <div>USAGE-CONTENT</div>,
}))
vi.mock('../components/settings/DataSection', () => ({
  DataSection: () => <div>DATA-CONTENT</div>,
}))
vi.mock('../components/settings/MySkillsSection', () => ({
  MySkillsSection: () => <div>MY-SKILLS-CONTENT</div>,
}))
vi.mock('../components/settings/MemorySection', () => ({
  MemorySection: () => <div>MEMORY-CONTENT</div>,
}))

beforeEach(async () => {
  await i18n.changeLanguage('en')
  vi.stubGlobal('__APP_VERSION__', '0.82.0')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('SettingsPage tabs', () => {
  it('renders tablist tabs with Account active by default', () => {
    render(<SettingsPage />)
    expect(screen.getByRole('tablist', { name: 'Settings sections' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Account' }).getAttribute('aria-selected')).toBe('true')

    // Default panel shows the account group, other groups stay mounted (hidden).
    expect(screen.getByText('SECURITY-CONTENT')).toBeTruthy()
    expect(screen.getByText('VOICE-CONTENT')).toBeTruthy()
  })

  it('shows the right panel when switching tabs', () => {
    render(<SettingsPage />)

    fireEvent.click(screen.getByRole('tab', { name: 'Providers' }))
    expect(
      screen.getByRole('tab', { name: 'Providers' }).getAttribute('aria-selected'),
    ).toBe('true')
    expect(screen.getByText('PROVIDER-PROFILES')).toBeTruthy()
    expect(screen.getByText('DEFAULT-PROVIDER')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Voice' }))
    expect(screen.getByText('VOICE-CONTENT')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Devices' }))
    expect(screen.getByText('DEVICES-CONTENT')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Data' }))
    expect(screen.getByText('USAGE-CONTENT')).toBeTruthy()
    expect(screen.getByText('DATA-CONTENT')).toBeTruthy()
    expect(screen.getByText('MY-SKILLS-CONTENT')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'More' }))
    expect(screen.getByText('Theme')).toBeTruthy()
    expect(screen.getByText('About the app')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Sign out of account' })).toBeTruthy()
    expect(screen.getByTestId('theme-switch')).toBeTruthy()
  })

  it('panels are reachable by sequential tab between hidden and shown state with correct roles', () => {
    render(<SettingsPage />)
    const account = screen.getByRole('tab', { name: 'Account' })
    account.focus()
    fireEvent.keyDown(account, { key: 'ArrowRight' })
    expect(
      screen.getByRole('tab', { name: 'Providers' }).getAttribute('aria-selected'),
    ).toBe('true')
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Providers' }))
    expect(screen.getByText('PROVIDER-PROFILES')).toBeTruthy()
  })
})
