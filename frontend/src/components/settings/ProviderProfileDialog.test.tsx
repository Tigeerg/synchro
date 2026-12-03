// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProviderProfile } from '../../api/types'
import i18n from '../../i18n'
import { ProviderProfileDialog } from './ProviderProfileDialog'

const createMock = vi.fn()
const updateMock = vi.fn()
const discoverMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  providerProfilesApi: {
    create: (...args: unknown[]) => createMock(...args),
    update: (...args: unknown[]) => updateMock(...args),
    discoverModels: (...args: unknown[]) => discoverMock(...args),
  },
}))

function profile(overrides: Partial<ProviderProfile> = {}): ProviderProfile {
  return {
    id: 'p1',
    name: 'AITunnel',
    kind: 'openai_compatible',
    base_url: 'https://api.example.com/v1',
    has_key: true,
    api_key_hint: 'zDsK',
    models: ['text-a', 'text-b'],
    image_models: ['img-a', 'img-b'],
    video_models: ['vid-a'],
    speech_models: ['sp-a', 'sp-b'],
    model_providers: {},
    default_model: 'text-a',
    default_image_model: null,
    default_video_model: null,
    default_audio_model: null,
    prices: {},
    enabled: true,
    created_at: '',
    updated_at: '',
    ...overrides,
  }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  createMock.mockReset()
  updateMock.mockReset()
  discoverMock.mockReset()
  createMock.mockResolvedValue(profile())
  updateMock.mockResolvedValue(profile())
})

describe('ProviderProfileDialog defaults', () => {
  it('shows the masked existing key as the API-key placeholder when editing', () => {
    render(
      <ProviderProfileDialog open profile={profile()} onClose={() => {}} onSaved={() => {}} />,
    )
    const keyInput = screen.getByLabelText(i18n.t('providers.form.apiKeyLabel'), {
      selector: 'input',
    }) as HTMLInputElement
    expect(keyInput.placeholder).toBe('••••zDsK')
  })

  it('falls back to the edit placeholder when editing with no key hint', () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({ api_key_hint: null })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    const keyInput = screen.getByLabelText(i18n.t('providers.form.apiKeyLabel'), {
      selector: 'input',
    }) as HTMLInputElement
    expect(keyInput.placeholder).toBe(i18n.t('providers.form.apiKeyEditPlaceholder'))
  })

  it('hides the exchange rate for AITunnel RUB prices', () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({
          base_url: 'https://api.aitunnel.ru/v1',
          rub_per_usd: 90,
        })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    expect(screen.queryByLabelText(i18n.t('providers.form.rateLabel'))).toBeNull()
  })

  it('shows the exchange rate for OpenRouter USD prices', () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({ base_url: 'https://openrouter.ai/api/v1', rub_per_usd: 90 })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    expect(screen.getByLabelText(i18n.t('providers.form.rateLabel'))).toBeTruthy()
  })

  it('shows the exchange rate when discovery reports USD prices', async () => {
    discoverMock.mockResolvedValue({
      models: ['model-a'],
      items: [],
      price_currency: 'USD',
    })
    render(
      <ProviderProfileDialog
        open
        profile={profile({ base_url: 'https://custom.example/v1', models: ['model-a'] })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    expect(screen.queryByLabelText(i18n.t('providers.form.rateLabel'))).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))
    await waitFor(() =>
      expect(screen.getByLabelText(i18n.t('providers.form.rateLabel'))).toBeTruthy(),
    )
  })

  it('keeps the exchange rate hidden when discovery reports RUB prices', async () => {
    discoverMock.mockResolvedValue({
      models: ['model-a'],
      items: [],
      price_currency: 'RUB',
    })
    render(
      <ProviderProfileDialog
        open
        profile={profile({ base_url: 'https://custom.example/v1', models: ['model-a'] })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))
    await waitFor(() => expect(discoverMock).toHaveBeenCalled())
    expect(screen.queryByLabelText(i18n.t('providers.form.rateLabel'))).toBeNull()
  })

  it('clears a stale rate when saving an AITunnel profile', async () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({ base_url: 'https://api.aitunnel.ru/v1', rub_per_usd: 90 })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalled())
    expect(updateMock.mock.calls[0][1]).toMatchObject({ rub_per_usd: null })
  })

  it('keeps a saved rate for an unrecognised provider', async () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({ base_url: 'https://custom.example/v1', rub_per_usd: 77 })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateMock).toHaveBeenCalled())
    expect(updateMock.mock.calls[0][1]).toMatchObject({ rub_per_usd: 77 })
  })

  it('lists only the selected models of each category in the default selects', () => {
    render(
      <ProviderProfileDialog open profile={profile()} onClose={() => {}} onSaved={() => {}} />,
    )
    const imageSelect = screen.getByLabelText(i18n.t('providers.form.defaultImageModel'), {
      selector: 'select',
    }) as HTMLSelectElement
    expect(Array.from(imageSelect.options).map((option) => option.value)).toEqual([
      '',
      'img-a',
      'img-b',
    ])

    const videoSelect = screen.getByLabelText(i18n.t('providers.form.defaultVideoModel'), {
      selector: 'select',
    }) as HTMLSelectElement
    expect(Array.from(videoSelect.options).map((option) => option.value)).toEqual(['', 'vid-a'])

    const audioSelect = screen.getByLabelText(i18n.t('providers.form.defaultAudioModel'), {
      selector: 'select',
    }) as HTMLSelectElement
    expect(Array.from(audioSelect.options).map((option) => option.value)).toEqual([
      '',
      'sp-a',
      'sp-b',
    ])
  })

  it('disables a default select when its category has no selected models', () => {
    render(
      <ProviderProfileDialog
        open
        profile={profile({ video_models: [] })}
        onClose={() => {}}
        onSaved={() => {}}
      />,
    )
    const videoSelect = screen.getByLabelText(i18n.t('providers.form.defaultVideoModel'), {
      selector: 'select',
    }) as HTMLSelectElement
    expect(videoSelect.disabled).toBe(true)
  })

  it('sends all three category defaults in the update payload', async () => {
    render(
      <ProviderProfileDialog open profile={profile()} onClose={() => {}} onSaved={() => {}} />,
    )
    fireEvent.change(
      screen.getByLabelText(i18n.t('providers.form.defaultImageModel'), { selector: 'select' }),
      { target: { value: 'img-b' } },
    )
    fireEvent.change(
      screen.getByLabelText(i18n.t('providers.form.defaultVideoModel'), { selector: 'select' }),
      { target: { value: 'vid-a' } },
    )
    fireEvent.change(
      screen.getByLabelText(i18n.t('providers.form.defaultAudioModel'), { selector: 'select' }),
      { target: { value: 'sp-b' } },
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.submitEdit') }))

    await waitFor(() => expect(updateMock).toHaveBeenCalled())
    const payload = updateMock.mock.calls[0]?.[1] as Record<string, unknown>
    expect(payload.default_image_model).toBe('img-b')
    expect(payload.default_video_model).toBe('vid-a')
    expect(payload.default_audio_model).toBe('sp-b')
  })

  it('sends null for an unset category default', async () => {
    render(
      <ProviderProfileDialog open profile={profile()} onClose={() => {}} onSaved={() => {}} />,
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.submitEdit') }))
    await waitFor(() => expect(updateMock).toHaveBeenCalled())
    const payload = updateMock.mock.calls[0]?.[1] as Record<string, unknown>
    expect(payload.default_image_model).toBeNull()
    expect(payload.default_video_model).toBeNull()
    expect(payload.default_audio_model).toBeNull()
  })
})
