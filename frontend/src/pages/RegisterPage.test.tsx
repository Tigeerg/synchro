// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { ApiError } from '../api/errors'
import { RegisterPage } from './RegisterPage'

const registerMock = vi.fn()
const navigateMock = vi.fn()
let searchParams: URLSearchParams

vi.mock('react-router-dom', () => ({
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => <a href={to}>{children}</a>,
  useNavigate: () => navigateMock,
  useSearchParams: () => [searchParams, vi.fn()],
}))

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ register: registerMock }),
}))

vi.mock('../i18n/useAppLanguage', () => ({
  useAppLanguage: () => ({
    language: 'en',
    setLanguage: vi.fn(),
    supportedLanguages: ['ru', 'en'],
  }),
}))

function fillStandardForm(invite?: string): void {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'user@test.dev' } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password123' } })
  fireEvent.change(screen.getByLabelText('Repeat password'), { target: { value: 'password123' } })
  if (invite !== undefined) {
    fireEvent.change(screen.getByLabelText('Invite code'), { target: { value: invite } })
  }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  registerMock.mockReset()
  navigateMock.mockReset()
  searchParams = new URLSearchParams()
  registerMock.mockResolvedValue(undefined)
})

describe('RegisterPage invite code', () => {
  it('prefills the invite code from the ?invite= URL parameter and sends it', async () => {
    searchParams = new URLSearchParams('invite=ABC123')
    render(<RegisterPage />)

    expect((screen.getByLabelText('Invite code') as HTMLInputElement).value).toBe('ABC123')

    fillStandardForm()
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(registerMock).toHaveBeenCalledWith(
      expect.objectContaining({ email: 'user@test.dev', invite_code: 'ABC123' }),
    )
    await waitFor(() => expect(navigateMock).toHaveBeenCalledWith('/', { replace: true }))
  })

  it('sends the typed invite code on register', async () => {
    render(<RegisterPage />)
    fillStandardForm('TYPED-CODE')
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(registerMock).toHaveBeenCalledWith(
      expect.objectContaining({ invite_code: 'TYPED-CODE' }),
    )
  })

  it('omits invite_code when the field is empty', async () => {
    render(<RegisterPage />)
    fillStandardForm()
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    const payload = registerMock.mock.calls[0][0] as Record<string, unknown>
    expect(payload.invite_code).toBeUndefined()
  })

  it('shows a clear invite message when registration is closed (403)', async () => {
    registerMock.mockRejectedValue(new ApiError('Registration is closed', 403))
    render(<RegisterPage />)
    fillStandardForm()
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(
      await screen.findByText(
        'Registration is closed: an invite code is required. Paste the code from the owner’s invite link.',
      ),
    ).toBeTruthy()
  })
})
