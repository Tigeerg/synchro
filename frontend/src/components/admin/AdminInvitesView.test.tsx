// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminInvitesView } from './AdminInvitesView'
import type { InviteCreated, InviteRead } from '../../api/types'

const listMock = vi.fn()
const createMock = vi.fn()
const revokeMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    invites: {
      list: (...args: unknown[]) => listMock(...args),
      create: (...args: unknown[]) => createMock(...args),
      revoke: (...args: unknown[]) => revokeMock(...args),
    },
  },
}))

const invite: InviteRead = {
  id: 'inv-1',
  code_hint: '••••-4F2K',
  tier: 'byok',
  max_uses: 0,
  used_count: 2,
  revoked: false,
  expires_at: null,
  note: 'pilot',
  created_at: '2026-01-01T10:00:00Z',
  status: 'active',
}

const created: InviteCreated = {
  ...invite,
  code: '7K2M-4F2K',
  link: 'https://synchro.example/register?invite=7K2M-4F2K',
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  createMock.mockReset()
  revokeMock.mockReset()
  listMock.mockResolvedValue({ items: [invite] })
})

describe('AdminInvitesView', () => {
  it('renders the invite list with code hint, tier, uses and status', async () => {
    render(<AdminInvitesView />)

    expect(await screen.findByText('••••-4F2K')).toBeTruthy()
    expect(screen.getByText('Bring your key')).toBeTruthy()
    expect(screen.getByText('Active')).toBeTruthy()
    expect(screen.getByText('2 / ' + '∞')).toBeTruthy()
    expect(screen.getByText('pilot')).toBeTruthy()
  })

  it('creates an invite and shows the one-time code and link', async () => {
    createMock.mockResolvedValue(created)
    render(<AdminInvitesView />)
    await screen.findByText('••••-4F2K')

    fireEvent.click(screen.getByRole('button', { name: 'Create invite' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))

    expect(await screen.findByText('7K2M-4F2K')).toBeTruthy()
    expect(
      screen.getByText('https://synchro.example/register?invite=7K2M-4F2K'),
    ).toBeTruthy()
    expect(createMock).toHaveBeenCalledWith({
      tier: 'byok',
      max_uses: 0,
      expires_at: null,
      default_token_limit: null,
      default_cost_limit: null,
      note: null,
    })
    expect(screen.getByRole('button', { name: 'Copy code' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeTruthy()
  })

  it('revokes an invite after confirmation', async () => {
    revokeMock.mockResolvedValue({ ...invite, revoked: true, status: 'revoked' })
    render(<AdminInvitesView />)
    await screen.findByText('••••-4F2K')

    fireEvent.click(screen.getByRole('button', { name: 'Revoke invite' }))
    fireEvent.click(screen.getByRole('button', { name: 'Revoke' }))

    await waitFor(() => expect(revokeMock).toHaveBeenCalledWith('inv-1'))
  })
})
