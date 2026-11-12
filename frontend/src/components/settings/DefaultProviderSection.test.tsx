// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { DefaultProviderSection } from './DefaultProviderSection'

const updateProfileMock = vi.fn()
const refreshModelsMock = vi.fn()

let currentUser: Record<string, unknown>
let providerProfilesValue: unknown[]

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: currentUser as never,
    updateProfile: (...args: unknown[]) => updateProfileMock(...args),
  }),
}))

vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({
    providerProfiles: providerProfilesValue,
    refreshModels: (...args: unknown[]) => refreshModelsMock(...args),
  }),
}))

const profiles = [
  { id: 'p-1', name: 'AITunnel', enabled: true } as never,
  { id: 'p-2', name: 'OpenRouter', enabled: true } as never,
  { id: 'p-3', name: 'Disabled', enabled: false } as never,
]

beforeEach(async () => {
  await i18n.changeLanguage('en')
  updateProfileMock.mockReset()
  updateProfileMock.mockResolvedValue(undefined)
  refreshModelsMock.mockReset()
  refreshModelsMock.mockResolvedValue(undefined)
  providerProfilesValue = profiles
  // By default the user has a platform key assigned, so the server-default
  // option is available. Tests that exercise "no key" override this.
  currentUser = {
    id: 'u1',
    display_name: 'Owner',
    email: 'o@synchro.local',
    locale: null,
    is_owner: true,
    default_provider_profile_id: null,
    default_image_model: null,
    model_preferences: {},
    tier: 'managed',
    platform_provider_id: 'pk-1',
  }
})

describe('DefaultProviderSection', () => {
  it('renders the server default plus enabled profiles and highlights the current one', () => {
    render(<DefaultProviderSection />)
    const select = screen.getByRole('combobox', {
      name: i18n.t('settings.defaultProviderTitle'),
    }) as HTMLSelectElement
    expect(select.value).toBe('')
    const optionValues = Array.from(select.options).map((option) => option.value)
    expect(optionValues).toEqual(['', 'p-1', 'p-2'])
    // Disabled profile is not offered for selection.
    expect(optionValues).not.toContain('p-3')
  })

  it('saves a chosen provider through updateProfile', async () => {
    render(<DefaultProviderSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultProviderTitle') }),
      { target: { value: 'p-1' } },
    )
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenCalledWith({ default_provider_profile_id: 'p-1' }),
    )
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe(i18n.t('settings.defaultProviderSaved')))
  })

  it('saves null when the server default is picked', async () => {
    render(<DefaultProviderSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultProviderTitle') }),
      { target: { value: '' } },
    )
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenCalledWith({ default_provider_profile_id: null }),
    )
  })

  it('refreshes the model catalog after changing the default provider', async () => {
    render(<DefaultProviderSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultProviderTitle') }),
      { target: { value: 'p-1' } },
    )
    await waitFor(() => expect(updateProfileMock).toHaveBeenCalled())
    await waitFor(() => expect(refreshModelsMock).toHaveBeenCalled())
  })

  it('does not refresh models when saving the default provider fails', async () => {
    updateProfileMock.mockRejectedValue(new Error('boom'))
    render(<DefaultProviderSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultProviderTitle') }),
      { target: { value: 'p-1' } },
    )
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(i18n.t('settings.defaultProviderError')))
    expect(refreshModelsMock).not.toHaveBeenCalled()
  })

  it('shows an error message when saving fails', async () => {
    updateProfileMock.mockRejectedValue(new Error('boom'))
    render(<DefaultProviderSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultProviderTitle') }),
      { target: { value: 'p-2' } },
    )
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(i18n.t('settings.defaultProviderError')))
  })

  it('labels the empty option as the server default', () => {
    render(<DefaultProviderSection />)
    expect(screen.getAllByRole('option')[0]?.textContent).toBe(i18n.t('settings.defaultProviderServer'))
  })

  it('hides the server-default option when the user has no assigned platform key', () => {
    currentUser = { ...currentUser, platform_provider_id: null }
    render(<DefaultProviderSection />)
    const select = screen.getByRole('combobox', {
      name: i18n.t('settings.defaultProviderTitle'),
    }) as HTMLSelectElement
    const optionValues = Array.from(select.options).map((option) => option.value)
    expect(optionValues).toEqual(['p-1', 'p-2'])
    expect(optionValues).not.toContain('')
  })

  it('hides the whole section when there are no profiles and no platform key', () => {
    providerProfilesValue = []
    currentUser = { ...currentUser, platform_provider_id: null, default_provider_profile_id: null }
    render(<DefaultProviderSection />)
    expect(screen.queryByRole('combobox')).toBeNull()
    expect(screen.queryByText(i18n.t('settings.defaultProviderTitle'))).toBeNull()
  })

  it('keeps the server-default option when a platform key is assigned', () => {
    render(<DefaultProviderSection />)
    const select = screen.getByRole('combobox', {
      name: i18n.t('settings.defaultProviderTitle'),
    }) as HTMLSelectElement
    const optionValues = Array.from(select.options).map((option) => option.value)
    expect(optionValues).toContain('')
  })
})