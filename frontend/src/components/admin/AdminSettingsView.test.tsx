// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminSettingsView } from './AdminSettingsView'
import type { AdminSettings } from '../../api/types'

const getMock = vi.fn()
const updateMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    settings: {
      get: (...args: unknown[]) => getMock(...args),
      update: (...args: unknown[]) => updateMock(...args),
    },
  },
}))

const settings: AdminSettings = {
  editable: {
    invite_only: false,
    default_tier: 'managed',
    default_quota_tokens: 100000,
    default_quota_rub: 500,
    trial_days: 7,
    trial_quota_tokens: 10000,
    trial_quota_rub: 50,
  },
  read_only: {
    edition: 'base',
    default_provider: 'aitunnel',
  },
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  getMock.mockReset()
  updateMock.mockReset()
  getMock.mockResolvedValue(settings)
})

describe('AdminSettingsView', () => {
  it('renders the editable form and the read-only block from the mocked API', async () => {
    render(<AdminSettingsView />)

    expect(await screen.findByLabelText('Default tier')).toBeTruthy()
    // Editable controls
    expect(screen.getByLabelText('Invite only')).toBeTruthy()
    expect((screen.getByLabelText('Default tier') as HTMLSelectElement).value).toBe('managed')
    // Default quota + trial numeric fields
    expect((screen.getAllByLabelText('Tokens')[0] as HTMLInputElement).value).toBe('100000')
    expect((screen.getAllByLabelText('Tokens')[1] as HTMLInputElement).value).toBe('10000')
    expect((screen.getAllByLabelText('Rubles, ₽')[0] as HTMLInputElement).value).toBe('500')
    expect((screen.getAllByLabelText('Rubles, ₽')[1] as HTMLInputElement).value).toBe('50')
    expect((screen.getByLabelText('Days') as HTMLInputElement).value).toBe('7')
    // Read-only block
    expect(screen.getByTestId('settings-edition').textContent).toBe('base')
    expect(screen.getByTestId('settings-provider').textContent).toBe('aitunnel')
    expect(screen.getByText('Changed in the server environment; a restart is required.')).toBeTruthy()
  })

  it('shows "not set" for a missing default provider', async () => {
    getMock.mockResolvedValue({
      ...settings,
      read_only: { edition: 'base', default_provider: undefined },
    })
    render(<AdminSettingsView />)
    expect(await screen.findByTestId('settings-provider')).toBeTruthy()
    expect(screen.getByTestId('settings-provider').textContent).toBe('not set')
  })

  it('saves via the confirm dialog and calls PATCH', async () => {
    updateMock.mockResolvedValue(settings)
    render(<AdminSettingsView />)
    await screen.findByLabelText('Default tier')

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith({
        invite_only: false,
        default_tier: 'managed',
        default_quota_tokens: 100000,
        default_quota_rub: 500,
        trial_days: 7,
        trial_quota_tokens: 10000,
        trial_quota_rub: 50,
      }),
    )
    expect(await screen.findByText('Settings saved.')).toBeTruthy()
  })

  it('rejects negative numbers without opening the confirm dialog', async () => {
    render(<AdminSettingsView />)
    await screen.findByLabelText('Default tier')

    fireEvent.change(screen.getByLabelText('Days'), { target: { value: '-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('All numeric values must be non-negative numbers.')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(updateMock).not.toHaveBeenCalled()
  })
})
