// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminUsersView } from './AdminUsersView'
import type { AdminUser, PlatformProvider, Preset } from '../../api/types'

const usersListMock = vi.fn()
const updateAccessMock = vi.fn()
const updateQuotasMock = vi.fn()
const resetMock = vi.fn()
const providersListMock = vi.fn()
const getPresetAccessMock = vi.fn()
const setPresetAccessMock = vi.fn()
const presetsListMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  catalogApi: {
    presets: (...args: unknown[]) => presetsListMock(...args),
  },
  adminApi: {
    users: {
      list: (...args: unknown[]) => usersListMock(...args),
      updateAccess: (...args: unknown[]) => updateAccessMock(...args),
      updateQuotas: (...args: unknown[]) => updateQuotasMock(...args),
      resetPassword: (...args: unknown[]) => resetMock(...args),
      getPresetAccess: (...args: unknown[]) => getPresetAccessMock(...args),
      setPresetAccess: (...args: unknown[]) => setPresetAccessMock(...args),
    },
    platformProviders: {
      list: (...args: unknown[]) => providersListMock(...args),
    },
    resetPassword: (...args: unknown[]) => resetMock(...args),
  },
}))

const provider: PlatformProvider = {
  id: 'pp-1',
  name: 'Main key',
  kind: 'openai_compatible',
  base_url: 'https://api.example.com/v1',
  models: [],
  image_models: [],
  video_models: [],
  speech_models: [],
  default_model: '',
  default_image_model: null,
  default_video_model: null,
  default_audio_model: null,
  prices: null,
  enabled: true,
  assigned_users: 0,
  spent_rub: 0,
  has_key: true,
  api_key_hint: 'abcd',
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
}

const users: AdminUser[] = [
  {
    id: 'u1',
    email: 'alice@test.dev',
    display_name: 'Alice',
    tier: 'byok',
    is_owner: false,
    is_active: true,
    platform_provider_id: null,
    platform_provider_name: null,
    trial_until: null,
    monthly_token_limit: 500,
    monthly_cost_limit: 1000,
    used_tokens: 100,
    used_cost_rub: 200,
    created_at: '2026-01-01T10:00:00Z',
    last_activity: '2026-02-01T10:00:00Z',
  },
  {
    id: 'u2',
    email: 'bob@test.dev',
    display_name: 'Bob',
    tier: 'managed',
    is_owner: false,
    is_active: true,
    platform_provider_id: 'pp-1',
    platform_provider_name: 'Main key',
    trial_until: null,
    monthly_token_limit: null,
    monthly_cost_limit: null,
    used_tokens: 10,
    used_cost_rub: 5,
    created_at: '2026-01-02T10:00:00Z',
    last_activity: null,
  },
  {
    id: 'u3',
    email: 'carol@test.dev',
    display_name: 'Carol',
    tier: 'trial',
    is_owner: false,
    is_active: false,
    platform_provider_id: null,
    platform_provider_name: null,
    trial_until: '2026-03-01T00:00:00Z',
    monthly_token_limit: 100,
    monthly_cost_limit: 50,
    used_tokens: 0,
    used_cost_rub: 0,
    created_at: '2026-01-03T10:00:00Z',
    last_activity: null,
  },
]

const presets: Preset[] = [
  { key: 'analyst', name: 'Analyst', description: 'Data analysis', default_agent_keys: ['agent-x'] },
  { key: 'writer', name: 'Writer', description: 'Writing', default_agent_keys: ['agent-y'] },
]

beforeEach(async () => {
  await i18n.changeLanguage('en')
  usersListMock.mockReset()
  updateAccessMock.mockReset()
  updateQuotasMock.mockReset()
  resetMock.mockReset()
  providersListMock.mockReset()
  getPresetAccessMock.mockReset()
  setPresetAccessMock.mockReset()
  presetsListMock.mockReset()
  usersListMock.mockResolvedValue({ items: users })
  providersListMock.mockResolvedValue({ items: [provider] })
  presetsListMock.mockResolvedValue({ items: presets })
})

async function renderLoaded(): Promise<HTMLElement> {
  render(<AdminUsersView />)
  return await screen.findByRole('table')
}

describe('AdminUsersView', () => {
  it('renders the user list with tier, key, quota and status', async () => {
    const table = await renderLoaded()

    expect(within(table).getByText('alice@test.dev')).toBeTruthy()
    expect(within(table).getByText('Bob')).toBeTruthy()
    expect(within(table).getByText('Bring your key')).toBeTruthy()
    expect(within(table).getByText('Main key')).toBeTruthy()
    expect(within(table).getAllByText('Active').length).toBe(2)
    expect(within(table).getByText('Paused')).toBeTruthy()
    // usage text rendered in the quota column
    expect(within(table).getByText(/100 \/ 500/)).toBeTruthy()
  })

  it('renders tier badge on a single line with nowrap', async () => {
    const table = await renderLoaded()

    const badge = within(table).getByText('Bring your key')
    expect(badge.className).toContain('whitespace-nowrap')
  })

  it('renders quota as numeric usage/limit when limited', async () => {
    const table = await renderLoaded()
    const aliceRow = within(table).getByText('alice@test.dev').closest('tr') as HTMLElement

    expect(within(aliceRow).getByText(/100 \/ 500/)).toBeTruthy()
    expect(within(aliceRow).getByText(/200 \/ 1,000/)).toBeTruthy()
  })

  it('renders quota as ∞ when the tier has no limit', async () => {
    const table = await renderLoaded()
    // bob has no monthly token/cost limits
    const bobRow = within(table).getByText('bob@test.dev').closest('tr') as HTMLElement

    expect(within(bobRow).getByText('∞')).toBeTruthy()
    expect(within(bobRow).getByText('∞ ₽')).toBeTruthy()
  })

  it('filters by search query', async () => {
    const table = await renderLoaded()

    fireEvent.change(screen.getByLabelText('Search users'), { target: { value: 'bob' } })

    expect(within(table).getByText('bob@test.dev')).toBeTruthy()
    expect(within(table).queryByText('alice@test.dev')).toBeNull()
  })

  it('filters by tier', async () => {
    const table = await renderLoaded()

    fireEvent.change(screen.getByLabelText('Tier filter'), { target: { value: 'trial' } })

    expect(within(table).queryByText('alice@test.dev')).toBeNull()
    expect(within(table).getByText('carol@test.dev')).toBeTruthy()
  })

  it('edits access and sends a PATCH, omitting trial_until for a non-trial tier', async () => {
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Edit access for alice@test.dev' }))

    expect(await screen.findByLabelText('Account tier')).toBeTruthy()
    // Trial field is only shown for the trial tier.
    expect(screen.queryByLabelText('Trial until')).toBeNull()
    fireEvent.change(screen.getByLabelText('Account tier'), { target: { value: 'managed' } })
    expect(screen.queryByLabelText('Trial until')).toBeNull()
    fireEvent.change(screen.getByLabelText('Platform key'), { target: { value: 'pp-1' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'Account active' }))

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateAccessMock).toHaveBeenCalledWith(
        'u1',
        expect.objectContaining({
          tier: 'managed',
          platform_provider_id: 'pp-1',
          is_active: false,
          trial_until: null,
        }),
      ),
    )
  })

  it('shows the trial field only for the trial tier and sends trial_until', async () => {
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Edit access for alice@test.dev' }))

    expect(await screen.findByLabelText('Account tier')).toBeTruthy()
    expect(screen.queryByLabelText('Trial until')).toBeNull()
    fireEvent.change(screen.getByLabelText('Account tier'), { target: { value: 'trial' } })
    const trialInput = screen.getByLabelText('Trial until')
    expect(trialInput).toBeTruthy()
    fireEvent.change(trialInput, { target: { value: '2026-12-01T12:00' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateAccessMock).toHaveBeenCalledWith(
        'u1',
        expect.objectContaining({
          tier: 'trial',
          trial_until: expect.any(String),
        }),
      ),
    )
  })

  it('shows the updated key hint about own keys without a platform key', async () => {
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Edit access for alice@test.dev' }))

    expect(
      await screen.findByText(/without a platform key, the user will work only with their own keys/i),
    ).toBeTruthy()
  })

  it('sets quotas via PATCH', async () => {
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Set quotas for alice@test.dev' }))

    const token = await screen.findByLabelText('Token limit')
    fireEvent.change(token, { target: { value: '500' } })
    fireEvent.change(screen.getByLabelText('Cost limit, ₽'), { target: { value: '1000' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateQuotasMock).toHaveBeenCalledWith('u1', {
        monthly_token_limit: 500,
        monthly_cost_limit: 1000,
      }),
    )
  })

  it('resets a password after confirmation', async () => {
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Reset password for alice@test.dev' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Reset password' }))

    await waitFor(() => expect(resetMock).toHaveBeenCalled())
    expect(resetMock).toHaveBeenCalledWith('u1', {})
  })

  it('loads presets and the current access when the preset dialog opens', async () => {
    getPresetAccessMock.mockResolvedValue({ user_id: 'u1', preset_keys: ['writer'] })
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Preset access for alice@test.dev' }))

    expect(await screen.findByText('Preset access')).toBeTruthy()
    await waitFor(() => expect(getPresetAccessMock).toHaveBeenCalledWith('u1'))
    expect(presetsListMock).toHaveBeenCalled()
    // The dialog renders the toggle and the preset checkboxes.
    expect(screen.getByRole('checkbox', { name: 'Restrict the set of presets' })).toBeTruthy()
    expect(screen.getByText('Analyst')).toBeTruthy()
    expect(screen.getByText('Writer')).toBeTruthy()
  })

  it('sends the picked keys as a restricted set via PUT', async () => {
    getPresetAccessMock.mockResolvedValue({ user_id: 'u1', preset_keys: [] })
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Preset access for alice@test.dev' }))

    const restrict = await screen.findByRole('checkbox', { name: 'Restrict the set of presets' })
    fireEvent.click(restrict)

    const writerCheckbox = screen.getByRole('checkbox', { name: /Writer/ })
    fireEvent.click(writerCheckbox)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(setPresetAccessMock).toHaveBeenCalledWith('u1', ['writer']),
    )
  })

  it('sends an empty list when left unrestricted', async () => {
    getPresetAccessMock.mockResolvedValue({ user_id: 'u1', preset_keys: ['analyst'] })
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Preset access for alice@test.dev' }))

    const restrict = await screen.findByRole('checkbox', { name: 'Restrict the set of presets' })
    // It starts checked because the user currently has one preset; turn it off.
    expect((restrict as HTMLInputElement).checked).toBe(true)
    fireEvent.click(restrict)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(setPresetAccessMock).toHaveBeenCalledWith('u1', []))
  })

  it('blocks saving when restriction is on but nothing is selected', async () => {
    getPresetAccessMock.mockResolvedValue({ user_id: 'u1', preset_keys: [] })
    const table = await renderLoaded()

    fireEvent.click(within(table).getByRole('button', { name: 'Preset access for alice@test.dev' }))

    const restrict = await screen.findByRole('checkbox', { name: 'Restrict the set of presets' })
    fireEvent.click(restrict)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(
      await screen.findByText('Select at least one preset, or turn the restriction off.'),
    ).toBeTruthy()
    expect(setPresetAccessMock).not.toHaveBeenCalled()
  })
})
