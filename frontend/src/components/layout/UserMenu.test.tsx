// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { UserMenu } from './UserMenu'

const { useAuthMock } = vi.hoisted(() => ({
  useAuthMock: vi.fn(() => ({
    user: { is_owner: true, email: 'owner@test.dev', display_name: 'Owner' },
    logout: vi.fn(),
  })),
}))

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => useAuthMock(),
}))

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
}))

vi.mock('../../i18n/useAppLanguage', () => ({
  useAppLanguage: () => ({
    language: 'en',
    setLanguage: vi.fn(),
    supportedLanguages: ['ru', 'en'],
  }),
}))

function openMenu(): void {
  fireEvent.click(screen.getByRole('button', { name: 'User menu' }))
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  useAuthMock.mockImplementation(() => ({
    user: { is_owner: true, email: 'owner@test.dev', display_name: 'Owner' },
    logout: vi.fn(),
  }))
})

describe('UserMenu admin entry', () => {
  it('shows a single admin panel item for the owner', () => {
    render(<UserMenu />)
    openMenu()
    const adminItems = screen.getAllByRole('menuitem', { name: 'Admin panel' })
    expect(adminItems).toHaveLength(1)
    expect(screen.queryByRole('menuitem', { name: 'Analytics' })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: 'Diagnostics' })).toBeNull()
  })

  it('shows no admin panel item for a non-owner', () => {
    useAuthMock.mockImplementation(() => ({
      user: { is_owner: false, email: 'user@test.dev', display_name: 'User' },
      logout: vi.fn(),
    }))
    render(<UserMenu />)
    openMenu()
    expect(screen.queryByRole('menuitem', { name: 'Admin panel' })).toBeNull()
  })
})
