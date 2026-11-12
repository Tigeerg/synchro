// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminInvitesView } from './AdminInvitesView'
import type { InviteCreated, InviteRead } from '../../api/types'

const listMock = vi.fn()
const createMock = vi.fn()
const revokeMock = vi.fn()
const removeMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    invites: {
      list: (...args: unknown[]) => listMock(...args),
      create: (...args: unknown[]) => createMock(...args),
      revoke: (...args: unknown[]) => revokeMock(...args),
      remove: (...args: unknown[]) => removeMock(...args),
    },
  },
}))

const baseInvite: Omit<InviteRead, 'code' | 'link'> = {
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

/** A listed invite where the owner cannot see the plaintext code. */
const invite: InviteRead = { ...baseInvite, code: null, link: null }

/** A listed invite where the owner can copy the code. */
const inviteWithCode: InviteRead = {
  ...baseInvite,
  code: '7K2M-4F2K',
  link: 'https://synchro.example/register?invite=7K2M-4F2K',
}

const created: InviteCreated = {
  ...baseInvite,
  code: '7K2M-4F2K',
  link: 'https://synchro.example/register?invite=7K2M-4F2K',
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  createMock.mockReset()
  revokeMock.mockReset()
  removeMock.mockReset()
  listMock.mockResolvedValue({ items: [invite] })
})

describe('AdminInvitesView', () => {
  it('renders the list with one status badge and no tier, hiding the code when absent', async () => {
    render(<AdminInvitesView />)

    expect(await screen.findAllByText('••••-4F2K')).toBeTruthy()
    expect(screen.getByText('Active')).toBeTruthy()
    expect(screen.queryByText('Bring your key')).toBeNull()
    expect(screen.getByText('2 / ' + '∞')).toBeTruthy()
    expect(screen.getByText((content) => content.includes('The code is no longer shown'))).toBeTruthy()
    expect(screen.getByText('pilot')).toBeTruthy()
  })

  it('shows inline copy actions next to the code and link, without duplicates or labeled buttons', async () => {
    listMock.mockResolvedValue({ items: [inviteWithCode] })
    render(<AdminInvitesView />)

    const codeText = await screen.findByText('7K2M-4F2K')
    const linkText = screen.getByText('https://synchro.example/register?invite=7K2M-4F2K')
    expect(codeText).toBeTruthy()
    expect(linkText).toBeTruthy()
    // Exactly one copy action per field — no duplicate top-right icons and no labeled big buttons.
    const copyCode = screen.getAllByRole('button', { name: 'Copy code' })
    const copyLink = screen.getAllByRole('button', { name: 'Copy link' })
    expect(copyCode).toHaveLength(1)
    expect(copyLink).toHaveLength(1)
    // The copy buttons are icon-only (no visible text label).
    expect(copyCode[0].querySelector('span:not(.sr-only)')).toBeNull()
    expect(copyLink[0].querySelector('span:not(.sr-only)')).toBeNull()
    // The copy icon sits to the LEFT of its value (button precedes the text in DOM order).
    expect(copyCode[0].compareDocumentPosition(codeText) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(copyLink[0].compareDocumentPosition(linkText) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // Two-column container (code/link on the left, meta on the right) is present.
    expect(screen.getByTestId('invite-details')).toBeTruthy()
    // The tier badge is gone: only the status badge remains.
    expect(screen.queryByText('Bring your key')).toBeNull()
  })

  it('copies the code and link from the inline icon buttons', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    listMock.mockResolvedValue({ items: [inviteWithCode] })
    render(<AdminInvitesView />)

    await screen.findByText('7K2M-4F2K')
    fireEvent.click(screen.getAllByRole('button', { name: 'Copy code' })[0])
    fireEvent.click(screen.getAllByRole('button', { name: 'Copy link' })[0])

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('7K2M-4F2K')
      expect(writeText).toHaveBeenCalledWith(
        'https://synchro.example/register?invite=7K2M-4F2K',
      )
    })
  })

  it('creates an invite without a tier and shows the one-time code and link', async () => {
    createMock.mockResolvedValue(created)
    render(<AdminInvitesView />)
    await screen.findAllByText('••••-4F2K')

    fireEvent.click(screen.getByRole('button', { name: 'Create invite' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))

    expect(await screen.findByText('7K2M-4F2K')).toBeTruthy()
    expect(
      screen.getByText('https://synchro.example/register?invite=7K2M-4F2K'),
    ).toBeTruthy()
    expect(createMock).toHaveBeenCalledWith({
      max_uses: 0,
      expires_at: null,
      note: null,
    })
    expect(screen.getByRole('button', { name: 'Copy code' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeTruthy()
  })

  it('revokes an invite after confirmation', async () => {
    revokeMock.mockResolvedValue({ ...inviteWithCode, revoked: true, status: 'revoked' })
    render(<AdminInvitesView />)
    await screen.findAllByText('••••-4F2K')

    fireEvent.click(screen.getByRole('button', { name: 'Revoke invite' }))
    fireEvent.click(screen.getByRole('button', { name: 'Revoke' }))

    await waitFor(() => expect(revokeMock).toHaveBeenCalledWith('inv-1'))
  })

  it('deletes an invite after confirmation and removes it from the list', async () => {
    removeMock.mockResolvedValue(undefined)
    render(<AdminInvitesView />)
    await screen.findAllByText('••••-4F2K')

    fireEvent.click(screen.getByRole('button', { name: 'Delete invite' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('inv-1'))
    expect(await screen.findByText('No invites yet. Create the first one.')).toBeTruthy()
  })
})
