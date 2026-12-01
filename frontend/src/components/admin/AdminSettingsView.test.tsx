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
    openrouter_rub_per_usd: null,
  },
  read_only: {
    edition: 'base',
    default_provider: 'openai_compatible',
    default_model: 'gpt-oss-20b',
    default_provider_source: 'platform',
    default_provider_name: 'OpenAI Compatible',
  },
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  getMock.mockReset()
  updateMock.mockReset()
  getMock.mockResolvedValue(settings)
})

describe('AdminSettingsView', () => {
  it('renders the three editable sections and the read-only block', async () => {
    render(<AdminSettingsView />)

    await screen.findByLabelText('Default tier')
    // Registration + sections
    expect(screen.getByLabelText('Invite only')).toBeTruthy()
    expect((screen.getByLabelText('Default tier') as HTMLSelectElement).value).toBe('managed')
    expect(screen.getByRole('button', { name: 'Save registration' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save quota' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save trial period' })).toBeTruthy()
    // Default quota + trial numeric fields
    expect(screen.getAllByLabelText('Tokens')[0]).toHaveProperty('value', '100000')
    expect(screen.getAllByLabelText('Tokens')[1]).toHaveProperty('value', '10000')
    expect(screen.getAllByLabelText('Rubles, ₽')[0]).toHaveProperty('value', '500')
    expect(screen.getAllByLabelText('Rubles, ₽')[1]).toHaveProperty('value', '50')
    expect(screen.getByLabelText('Days')).toHaveProperty('value', '7')
    // Read-only block
    expect(screen.getByTestId('settings-edition').textContent).toBe('base')
    expect(screen.getByTestId('settings-provider').textContent).toBe('openai_compatible')
    expect(screen.getByTestId('settings-provider-name').textContent).toBe('OpenAI Compatible')
    expect(screen.getByTestId('settings-model').textContent).toBe('gpt-oss-20b')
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

  it('saves the registration section with only its own fields', async () => {
    updateMock.mockResolvedValue(settings)
    render(<AdminSettingsView />)
    await screen.findByLabelText('Invite only')

    fireEvent.click(screen.getByRole('button', { name: 'Save registration' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith({
        invite_only: false,
        default_tier: 'managed',
      }),
    )
    expect(await screen.findByText('Settings saved.')).toBeTruthy()
  })

  it('saves empty default quotas as null without a validation error', async () => {
    updateMock.mockResolvedValue(settings)
    render(<AdminSettingsView />)
    await screen.findByRole('button', { name: 'Save quota' })

    fireEvent.change(screen.getAllByLabelText('Tokens')[0], { target: { value: '' } })
    fireEvent.change(screen.getAllByLabelText('Rubles, ₽')[0], { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save quota' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith({
        default_quota_tokens: null,
        default_quota_rub: null,
      }),
    )
    expect(screen.queryByText('All numeric values must be non-negative numbers.')).toBeNull()
  })

  it('rejects a negative quota with an error and does not call update', async () => {
    render(<AdminSettingsView />)
    await screen.findByRole('button', { name: 'Save quota' })

    fireEvent.change(screen.getAllByLabelText('Tokens')[0], { target: { value: '-5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save quota' }))

    expect(await screen.findByText('All numeric values must be non-negative numbers.')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(updateMock).not.toHaveBeenCalled()
  })

  it('requires a trial_days value and shows a trial-specific error', async () => {
    render(<AdminSettingsView />)
    await screen.findByRole('button', { name: 'Save trial period' })

    fireEvent.change(screen.getByLabelText('Days'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save trial period' }))

    expect(await screen.findByText('Provide the number of trial days.')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(updateMock).not.toHaveBeenCalled()
  })

  it('keeps trial quota empty as null while saving the trial section', async () => {
    updateMock.mockResolvedValue(settings)
    render(<AdminSettingsView />)
    await screen.findByRole('button', { name: 'Save trial period' })

    fireEvent.click(screen.getByRole('button', { name: 'Save trial period' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith({
        trial_days: 7,
        trial_quota_tokens: 10000,
        trial_quota_rub: 50,
      }),
    )
  })

  it('switches the invite hint when toggling the checkbox', async () => {
    render(<AdminSettingsView />)
    const checkbox = (await screen.findByLabelText('Invite only')) as HTMLInputElement

    expect(checkbox.checked).toBe(false)
    expect(
      screen.getByText('Registration is currently open. Check to restrict sign-up to invites.'),
    ).toBeTruthy()

    fireEvent.click(checkbox)
    expect(
      screen.getByText(
        'Registration is currently invite-only. Uncheck to allow open registration.',
      ),
    ).toBeTruthy()
  })

  it('shows platform provider source', async () => {
    render(<AdminSettingsView />)
    expect(await screen.findByTestId('settings-provider-source')).toBeTruthy()
    expect(screen.getByTestId('settings-provider-source').textContent).toBe('platform key')
  })

  it('shows env provider source', async () => {
    getMock.mockResolvedValue({
      ...settings,
      read_only: { edition: 'base', default_provider_source: 'env', default_provider_name: undefined },
    })
    render(<AdminSettingsView />)
    expect(await screen.findByTestId('settings-provider-source')).toBeTruthy()
    expect(screen.getByTestId('settings-provider-source').textContent).toBe('server environment')
    expect(screen.queryByTestId('settings-provider-name')).toBeNull()
  })
})
