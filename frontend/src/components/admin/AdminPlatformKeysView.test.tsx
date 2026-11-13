// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminPlatformKeysView } from './AdminPlatformKeysView'
import { ApiError } from '../../api/errors'
import type { DiscoveredModel, PlatformProvider } from '../../api/types'

const listMock = vi.fn()
const createMock = vi.fn()
const updateMock = vi.fn()
const removeMock = vi.fn()
const discoverMock = vi.fn()
const platformDiscoverMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    platformProviders: {
      list: (...args: unknown[]) => listMock(...args),
      create: (...args: unknown[]) => createMock(...args),
      update: (...args: unknown[]) => updateMock(...args),
      remove: (...args: unknown[]) => removeMock(...args),
      discoverModels: (...args: unknown[]) => platformDiscoverMock(...args),
    },
  },
  providerProfilesApi: {
    discoverModels: (...args: unknown[]) => discoverMock(...args),
  },
}))

const provider: PlatformProvider = {
  id: 'pp-1',
  name: 'AITunnel main',
  kind: 'openai_compatible',
  base_url: 'https://api.example.com/v1',
  models: ['model-a', 'model-b'],
  image_models: [],
  video_models: [],
  speech_models: [],
  default_model: 'model-a',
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

function model(
  id: string,
  category: string,
  overrides: Partial<DiscoveredModel> = {},
): DiscoveredModel {
  return {
    id,
    category,
    provider: null,
    input_price: null,
    output_price: null,
    price_from: null,
    price_to: null,
    selectable: true,
    ...overrides,
  }
}

const textDiscovered = {
  models: ['m-a', 'm-b', 'm-c'],
  items: [
    model('m-a', 'chat', { input_price: 1, output_price: 2, price_unit: 'tokens' }),
    model('m-b', 'text', { provider: 'x' }),
    model('m-c', 'text'),
  ],
}

/** Covers all four togglable categories so the dialog groups and routes each. */
const richDiscovered = {
  models: ['m-a', 'img-1', 'vid-1', 'aud-1'],
  items: [
    model('m-a', 'chat', { input_price: 1, output_price: 2, price_unit: 'tokens' }),
    model('img-1', 'images', { price_unit: 'image', price_from: 5, price_to: 5 }),
    model('vid-1', 'videos', { price_unit: 'request', price_from: 10, price_to: 10 }),
    model('aud-1', 'audio', { price_unit: 'second', price_from: 0.5, price_to: 0.5 }),
  ],
}

const editDiscovered = {
  models: ['model-a', 'model-b'],
  items: [model('model-a', 'chat'), model('model-b', 'text')],
}

async function openCreate(): Promise<void> {
  render(<AdminPlatformKeysView />)
  await screen.findByText('AITunnel main')
  fireEvent.click(screen.getByRole('button', { name: 'Add platform key' }))
}

async function openEdit(): Promise<void> {
  render(<AdminPlatformKeysView />)
  await screen.findByText('AITunnel main')
  fireEvent.click(screen.getByRole('button', { name: 'Edit the platform key “AITunnel main”' }))
}

async function fillAndLoadModels(): Promise<void> {
  fireEvent.change(screen.getByLabelText('Base URL'), {
    target: { value: 'https://api.test/v1' },
  })
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test-1234' } })
  fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))
  await waitFor(() => expect(discoverMock).toHaveBeenCalled())
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  createMock.mockReset()
  updateMock.mockReset()
  removeMock.mockReset()
  discoverMock.mockReset()
  platformDiscoverMock.mockReset()
  listMock.mockResolvedValue({ items: [provider] })
  discoverMock.mockResolvedValue(textDiscovered)
  platformDiscoverMock.mockResolvedValue(editDiscovered)
})

describe('AdminPlatformKeysView', () => {
  it('renders the list with masked key, kind, models and default model', async () => {
    render(<AdminPlatformKeysView />)

    expect(await screen.findByText('AITunnel main')).toBeTruthy()
    expect(screen.getByText('••••abcd')).toBeTruthy()
    expect(screen.getByText('OpenAI-compatible')).toBeTruthy()
    expect(screen.getByText('model-a, model-b')).toBeTruthy()
    expect(screen.getByText('model-a')).toBeTruthy()
    expect(screen.getByText('enabled')).toBeTruthy()
  })

  it('shows the ModelDiscovery picker: categories, filter, sort and prices', async () => {
    discoverMock.mockResolvedValue(richDiscovered)
    await openCreate()
    await fillAndLoadModels()

    // Categories (used as group headers and filter buttons).
    await screen.findByRole('checkbox', { name: /m-a/ })
    expect(screen.getAllByText('Images').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Video').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Sound').length).toBeGreaterThan(0)

    // Filter and sort controls.
    expect(screen.getByLabelText('Filter by name')).toBeTruthy()
    expect(screen.getByLabelText('Sort')).toBeTruthy()

    // Prices per category (token, image, request, second).
    expect(screen.getAllByText('1 / 2 ₽ per 1M').length).toBeGreaterThan(0)
    expect(screen.getAllByText('5 ₽ per image').length).toBeGreaterThan(0)
  })

  it('creates a key sending category models and per-category defaults', async () => {
    discoverMock.mockResolvedValue(richDiscovered)
    await openCreate()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test key' } })
    await fillAndLoadModels()
    await screen.findByRole('checkbox', { name: /m-a/ })

    fireEvent.click(screen.getByRole('checkbox', { name: /m-a/ }))
    fireEvent.click(screen.getByRole('checkbox', { name: /img-1/ }))
    fireEvent.click(screen.getByRole('checkbox', { name: /vid-1/ }))
    fireEvent.click(screen.getByRole('checkbox', { name: /aud-1/ }))

    // Text default offers only the selected text models.
    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['m-a'])
    fireEvent.change(defaultSelect, { target: { value: 'm-a' } })

    // Per-category defaults come from their own selected lists.
    fireEvent.change(screen.getByLabelText('Default image model'), { target: { value: 'img-1' } })
    fireEvent.change(screen.getByLabelText('Default video model'), { target: { value: 'vid-1' } })
    fireEvent.change(screen.getByLabelText('Default audio model'), { target: { value: 'aud-1' } })

    fireEvent.click(screen.getByRole('button', { name: 'Add key' }))

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Test key',
          kind: 'openai_compatible',
          base_url: 'https://api.test/v1',
          models: ['m-a'],
          image_models: ['img-1'],
          video_models: ['vid-1'],
          speech_models: ['aud-1'],
          default_model: 'm-a',
          default_image_model: 'img-1',
          default_video_model: 'vid-1',
          default_audio_model: 'aud-1',
          api_key: 'sk-test-1234',
          enabled: true,
        }),
      ),
    )
  })

  it('Select all / Clear all pick and clear across text + image + video + speech', async () => {
    discoverMock.mockResolvedValue(richDiscovered)
    await openCreate()
    await fillAndLoadModels()
    await screen.findByRole('checkbox', { name: /m-a/ })

    fireEvent.click(screen.getByRole('button', { name: 'Select all' }))

    expect((screen.getByRole('checkbox', { name: /m-a/ }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole('checkbox', { name: /img-1/ }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole('checkbox', { name: /vid-1/ }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole('checkbox', { name: /aud-1/ }) as HTMLInputElement).checked).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))

    expect((screen.getByRole('checkbox', { name: /m-a/ }) as HTMLInputElement).checked).toBe(false)
    expect((screen.getByRole('checkbox', { name: /img-1/ }) as HTMLInputElement).checked).toBe(false)
    expect((screen.getByRole('checkbox', { name: /vid-1/ }) as HTMLInputElement).checked).toBe(false)
    expect((screen.getByRole('checkbox', { name: /aud-1/ }) as HTMLInputElement).checked).toBe(false)
  })

  it('default model select lists only selected text models', async () => {
    await openCreate()
    await fillAndLoadModels()

    fireEvent.click(await screen.findByRole('checkbox', { name: /m-a/ }))
    fireEvent.click(screen.getByRole('checkbox', { name: /m-c/ }))

    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['m-a', 'm-c'])
    expect([...defaultSelect.options].some((option) => option.value === 'm-b')).toBe(false)
    expect(defaultSelect.value).toBe('m-a')
  })

  it('edit initialises from the provider and loads models via the stored key (platform endpoint)', async () => {
    platformDiscoverMock.mockResolvedValue(editDiscovered)
    updateMock.mockResolvedValue(provider)
    await openEdit()

    // Base URL is prefilled and no API key is typed, yet models can be loaded
    // because the key is already saved server-side. The dialog must route to
    // the owner platform endpoint that uses the stored key — NOT the generic
    // discovery with an empty api_key.
    fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))
    await waitFor(() => expect(platformDiscoverMock).toHaveBeenCalledWith('pp-1'))
    expect(discoverMock).not.toHaveBeenCalled()

    const modelA = await screen.findByRole('checkbox', { name: /model-a/ })
    expect((modelA as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole('checkbox', { name: /model-b/ }) as HTMLInputElement).checked).toBe(true)

    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['model-a', 'model-b'])
    expect(defaultSelect.value).toBe('model-a')

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        'pp-1',
        expect.objectContaining({
          name: 'AITunnel main',
          models: ['model-a', 'model-b'],
          image_models: [],
          video_models: [],
          speech_models: [],
          default_model: 'model-a',
          default_image_model: null,
          default_video_model: null,
          default_audio_model: null,
          enabled: true,
        }),
      ),
    )
    expect(updateMock.mock.calls[0][1].api_key).toBeUndefined()
  })

  it('edit opens the dialog fully pre-filled from the provider', async () => {
    updateMock.mockResolvedValue(provider)
    await openEdit()

    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toBe('AITunnel main')
    expect((screen.getByLabelText('Base URL') as HTMLInputElement).value).toBe(
      'https://api.example.com/v1',
    )
    expect((screen.getByLabelText('API type') as HTMLSelectElement).value).toBe(
      'openai_compatible',
    )

    // The stored key is never surfaced: the field is empty with a masked
    // placeholder pointing at the saved key, so a save keeps it unchanged.
    const apiKey = screen.getByLabelText('API key') as HTMLInputElement
    expect(apiKey.value).toBe('')
    expect(apiKey.placeholder).toBe('••••abcd')

    // Default text model pre-filled from the provider's own model list.
    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['model-a', 'model-b'])
    expect(defaultSelect.value).toBe('model-a')

    // The key stays enabled.
    expect((screen.getByLabelText(/Key enabled/) as HTMLInputElement).checked).toBe(true)
  })

  it('edit resets stale / out-of-range defaults instead of blocking a valid save', async () => {
    const stale: PlatformProvider = {
      ...provider,
      id: 'pp-2',
      name: 'Stale defaults',
      models: ['model-a'],
      image_models: ['kept-img'],
      default_model: 'stale-model',
      default_image_model: 'kept-img',
    }
    listMock.mockResolvedValue({ items: [stale] })
    updateMock.mockResolvedValue(stale)
    render(<AdminPlatformKeysView />)
    await screen.findByText('Stale defaults')
    fireEvent.click(screen.getByRole('button', { name: 'Edit the platform key “Stale defaults”' }))

    // The out-of-range text default is reset to the first selected text model,
    // and an in-range category default is preserved.
    expect((screen.getByLabelText('Default model') as HTMLSelectElement).value).toBe('model-a')

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        'pp-2',
        expect.objectContaining({
          name: 'Stale defaults',
          models: ['model-a'],
          default_model: 'model-a',
          default_image_model: 'kept-img',
          default_video_model: null,
          default_audio_model: null,
        }),
      ),
    )
    // An empty key field is never sent back to the server.
    expect(updateMock.mock.calls[0][1].api_key).toBeUndefined()
    // A valid edit does not surface the generic validation banner.
    expect(
      screen.queryByText('Fill in the name, set the API details and allow at least one model.'),
    ).toBeNull()
  })

  it('edit with a re-typed key uses the generic discovery with that key', async () => {
    platformDiscoverMock.mockResolvedValue(editDiscovered)
    await openEdit()

    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-new-5678' } })
    fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))

    await waitFor(() =>
      expect(discoverMock).toHaveBeenCalledWith({
        base_url: 'https://api.example.com/v1',
        api_key: 'sk-new-5678',
        profile_id: undefined,
      }),
    )
    expect(platformDiscoverMock).not.toHaveBeenCalled()
    await screen.findByRole('checkbox', { name: /m-a/ })
  })

  it('shows a hint and does not call the API when creating without a key', async () => {
    await openCreate()

    // No Base URL / API key yet → the hint is shown and the button is disabled.
    fireEvent.change(screen.getByLabelText('Base URL'), {
      target: { value: 'https://api.test/v1' },
    })
    expect(screen.getByText('Enter a key to load models.')).toBeTruthy()
    const button = screen.getByRole('button', { name: 'Load model list' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)

    fireEvent.click(button)
    await new Promise((resolve) => setTimeout(resolve, 10))
    expect(discoverMock).not.toHaveBeenCalled()
    expect(platformDiscoverMock).not.toHaveBeenCalled()
  })

  it('renders discovery errors in the discovery area without the save-validation banner', async () => {
    platformDiscoverMock.mockRejectedValue(new ApiError('Key rejected'))
    await openEdit()

    fireEvent.click(screen.getByRole('button', { name: 'Load model list' }))

    // The real API error shows in the discovery area…
    await screen.findByText('Key rejected')
    // …and does NOT surface the generic save-validation banner.
    expect(
      screen.queryByText('Fill in the name, set the API details and allow at least one model.'),
    ).toBeNull()
    expect(platformDiscoverMock).toHaveBeenCalledWith('pp-1')
  })

  it('does not show the generic validation error for valid input, and clears it on change', async () => {
    await openCreate()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test key' } })
    await fillAndLoadModels()
    await screen.findByRole('checkbox', { name: /m-a/ })
    fireEvent.click(screen.getByRole('checkbox', { name: /m-a/ }))

    // Fields are filled and a model is selected → save must NOT show the error.
    fireEvent.click(screen.getByRole('button', { name: 'Add key' }))
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'Test key', models: ['m-a'] }),
      ),
    )
    expect(
      screen.queryByText('Fill in the name, set the API details and allow at least one model.'),
    ).toBeNull()
  })

  it('shows the generic validation error on an invalid save and clears it on change', async () => {
    await openCreate()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test key' } })
    await fillAndLoadModels()
    await screen.findByRole('checkbox', { name: /m-a/ })

    // No model selected → save is invalid and must surface the generic error.
    fireEvent.click(screen.getByRole('button', { name: 'Add key' }))
    expect(
      screen.getByText('Fill in the name, set the API details and allow at least one model.'),
    ).toBeTruthy()

    // Selecting a model clears the generic error.
    fireEvent.click(screen.getByRole('checkbox', { name: /m-a/ }))
    expect(
      screen.queryByText('Fill in the name, set the API details and allow at least one model.'),
    ).toBeNull()
  })

  it('deletes a key after confirmation', async () => {
    removeMock.mockResolvedValue(undefined)
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Delete the platform key “AITunnel main”' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))

    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('pp-1'))
  })

  it('toggles enabled inline via patch', async () => {
    updateMock.mockResolvedValue({ ...provider, enabled: false })
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('checkbox', { name: 'Toggle «AITunnel main»' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('pp-1', { enabled: false }),
    )
  })
})
