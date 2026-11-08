// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { LoginPage } from './LoginPage'

const oauthProvidersMock = vi.fn()

vi.mock('../api/endpoints', () => ({
  authApi: {
    oauthProviders: (...args: unknown[]) => oauthProvidersMock(...args),
  },
}))

vi.mock('react-router-dom', () => ({
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => <a href={to}>{children}</a>,
  useLocation: () => ({ hash: '' }),
  useNavigate: () => vi.fn(),
  useSearchParams: () => [new URLSearchParams(), vi.fn()],
}))

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({
    login: vi.fn(),
    adoptTokens: vi.fn(),
  }),
}))

vi.mock('../i18n/useAppLanguage', () => ({
  useAppLanguage: () => ({
    language: 'en',
    setLanguage: vi.fn(),
    supportedLanguages: ['ru', 'en'],
  }),
}))

beforeEach(async () => {
  await i18n.changeLanguage('en')
  oauthProvidersMock.mockReset()
  oauthProvidersMock.mockResolvedValue({ items: [] })
})

describe('LoginPage forgot-password dialog', () => {
  it('opens an informational dialog from the "Forgot your password?" control', async () => {
    render(<LoginPage />)

    fireEvent.click(screen.getByRole('button', { name: 'Forgot your password?' }))

    expect(
      await screen.findByText(
        'Password resets are performed by the service owner. Contact them and they will set a new password in the admin panel.',
      ),
    ).toBeTruthy()
    expect(screen.getAllByText('Forgot your password?').length).toBe(2)
  })

  it('closes the dialog with the close button', async () => {
    render(<LoginPage />)

    fireEvent.click(screen.getByRole('button', { name: 'Forgot your password?' }))
    await screen.findByText(
      'Password resets are performed by the service owner. Contact them and they will set a new password in the admin panel.',
    )
    fireEvent.click(screen.getAllByRole('button', { name: 'Close' })[1])
    expect(
      screen.queryByText(
        'Password resets are performed by the service owner. Contact them and they will set a new password in the admin panel.',
      ),
    ).toBeNull()
  })
})