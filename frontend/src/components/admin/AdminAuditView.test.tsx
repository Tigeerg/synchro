// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminAuditView } from './AdminAuditView'
import type { AdminAuditEntry } from '../../api/types'

const listMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    audit: {
      list: (...args: unknown[]) => listMock(...args),
    },
  },
}))

function entry(overrides: Partial<AdminAuditEntry>): AdminAuditEntry {
  return {
    id: 'a1',
    created_at: '2026-01-01T10:00:00Z',
    actor_id: 'u1',
    actor_email: 'admin@example.com',
    action: 'settings.update',
    target_type: 'settings',
    target_id: '',
    details: { invite_only: true },
    ...overrides,
  }
}

const twoEntries: AdminAuditEntry[] = [
  entry({}),
  entry({
    id: 'a2',
    actor_email: 'helper@example.com',
    action: 'users.reset_password',
    target_type: 'user',
    target_id: 'u9',
    details: 'reset',
  }),
]

function manyEntries(count: number): AdminAuditEntry[] {
  return Array.from({ length: count }, (_, index) =>
    entry({ id: `a${index}`, actor_email: `user${index}@example.com` }),
  )
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  listMock.mockResolvedValue({ items: twoEntries, total: 2 })
})

describe('AdminAuditView', () => {
  it('renders audit rows with actor, action, target and details', async () => {
    render(<AdminAuditView />)

    expect(await screen.findByText('Audit')).toBeTruthy()
    const table = screen.getByTestId('audit-table')
    expect(within(table).getByText('admin@example.com')).toBeTruthy()
    expect(within(table).getByText('helper@example.com')).toBeTruthy()
    expect(within(table).getByText('settings.update')).toBeTruthy()
    expect(within(table).getByText('users.reset_password')).toBeTruthy()
    expect(within(table).getByText('user · u9')).toBeTruthy()
    expect(within(table).getByText('reset')).toBeTruthy()
    // Column headers
    expect(within(table).getByText(/^Time$/)).toBeTruthy()
    expect(within(table).getByText(/^Who$/)).toBeTruthy()
    expect(within(table).getByText(/^Action$/)).toBeTruthy()
    // Filters are present
    expect(screen.getByLabelText('Action')).toBeTruthy()
    expect(screen.getByLabelText('From')).toBeTruthy()
    expect(screen.getByLabelText('To')).toBeTruthy()
    expect(screen.getByLabelText('Per page')).toBeTruthy()
  })

  it('applies the action filter and reloads', async () => {
    render(<AdminAuditView />)
    await screen.findByText('Audit')

    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'settings.update' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => {
      const lastCall = listMock.mock.calls[listMock.mock.calls.length - 1]?.[0] as {
        action?: string
        limit?: number
        offset?: number
      }
      expect(lastCall.action).toBe('settings.update')
      expect(lastCall.limit).toBe(20)
      expect(lastCall.offset).toBe(0)
    })
  })

  it('changes the page size and reloads with the new limit', async () => {
    listMock.mockResolvedValue({ items: manyEntries(20), total: 45 })
    render(<AdminAuditView />)
    await screen.findByText('Audit')

    fireEvent.change(screen.getByLabelText('Per page'), { target: { value: '50' } })
    await waitFor(() => {
      const lastCall = listMock.mock.calls[listMock.mock.calls.length - 1]?.[0] as {
        limit?: number
      }
      expect(lastCall.limit).toBe(50)
    })
  })

  it('paginates forward when there are more pages', async () => {
    listMock.mockResolvedValue({ items: manyEntries(20), total: 45 })
    render(<AdminAuditView />)
    await screen.findByText('Audit')

    expect(screen.getByTestId('audit-page').textContent).toContain('1 / 3')
    expect(screen.getByRole('button', { name: 'Forward' }).hasAttribute('disabled')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Forward' }))

    await waitFor(() => {
      const lastCall = listMock.mock.calls[listMock.mock.calls.length - 1]?.[0] as {
        offset?: number
      }
      expect(lastCall.offset).toBe(20)
    })
  })

  it('shows an empty state when there are no entries', async () => {
    listMock.mockResolvedValue({ items: [], total: 0 })
    render(<AdminAuditView />)
    expect(await screen.findByText('No entries. Adjust the filters or click Refresh.')).toBeTruthy()
  })
})
