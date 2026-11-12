// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminPlatformKeysView } from './AdminPlatformKeysView'
import type { PlatformProvider } from '../../api/types'

const listMock = vi.fn()
const createMock = vi.fn()
const updateMock = vi.fn()
const removeMock = vi.fn()
const discoverMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    platformProviders: {
      list: (...args: unknown[]) => listMock(...args),
      create: (...args: unknown[]) => createMock(...args),
      update: (...args: unknown[]) => updateMock(...args),
      remove: (...args: unknown[]) => removeMock(...args),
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
  default_model: 'model-a',
  prices: null,
  enabled: true,
  has_key: true,
  api_key_hint: 'abcd',
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
}

const discovered = {
  models: ['m-a', 'm-b', 'm-c'],
  items: [
    {
      id: 'm-a',
      category: 'chat',
      provider: null,
      input_price: 1,
      output_price: 2,
      price_unit: 'tokens' as const,
      price_from: null,
      price_to: null,
    },
    {
      id: 'm-b',
      category: 'text',
      provider: 'x',
      input_price: null,
      output_price: null,
      price_unit: null,
      price_from: null,
      price_to: null,
    },
    {
      id: 'm-c',
      category: 'text',
      provider: null,
      input_price: null,
      output_price: null,
      price_unit: null,
      price_from: null,
      price_to: null,
    },
  ],
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  createMock.mockReset()
  updateMock.mockReset()
  removeMock.mockReset()
  discoverMock.mockReset()
  listMock.mockResolvedValue({ items: [provider] })
  discoverMock.mockResolvedValue(discovered)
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

  it('shows model checkboxes after loading the list', async () => {
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Add platform key' }))
    fireEvent.change(screen.getByLabelText('Base URL'), {
      target: { value: 'https://api.test/v1' },
    })
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test-1234' } })
    fireEvent.click(screen.getByRole('button', { name: 'Load models' }))

    await waitFor(() => expect(discoverMock).toHaveBeenCalled())

    const m1 = await screen.findByLabelText('m-a')
    expect(m1).toBeTruthy()
    expect(screen.getByLabelText('m-b')).toBeTruthy()
    expect(screen.getByLabelText('m-c')).toBeTruthy()
    expect(discoverMock).toHaveBeenCalledWith({
      base_url: 'https://api.test/v1',
      api_key: 'sk-test-1234',
    })
  })

  it('creates a key sending api_key, models and a default that is within the selection', async () => {
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Add platform key' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test key' } })
    fireEvent.change(screen.getByLabelText('Base URL'), {
      target: { value: 'https://api.test/v1' },
    })
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test-1234' } })
    fireEvent.click(screen.getByRole('button', { name: 'Load models' }))

    fireEvent.click(await screen.findByLabelText('m-a'))
    fireEvent.click(screen.getByLabelText('m-b'))

    // Default select offers only the selected models.
    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['m-a', 'm-b'])
    fireEvent.change(defaultSelect, { target: { value: 'm-b' } })

    fireEvent.click(screen.getByRole('button', { name: 'Add key' }))

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Test key',
          kind: 'openai_compatible',
          base_url: 'https://api.test/v1',
          models: ['m-a', 'm-b'],
          default_model: 'm-b',
          api_key: 'sk-test-1234',
          enabled: true,
        }),
      ),
    )
  })

  it('default model select lists only selected models', async () => {
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Add platform key' }))
    fireEvent.change(screen.getByLabelText('Base URL'), {
      target: { value: 'https://api.test/v1' },
    })
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test-1234' } })
    fireEvent.click(screen.getByRole('button', { name: 'Load models' }))

    fireEvent.click(await screen.findByLabelText('m-a'))
    fireEvent.click(screen.getByLabelText('m-c'))

    const defaultSelect = screen.getByLabelText('Default model') as HTMLSelectElement
    expect([...defaultSelect.options].map((option) => option.value)).toEqual(['m-a', 'm-c'])
    expect([...defaultSelect.options].some((option) => option.value === 'm-b')).toBe(false)
    expect(defaultSelect.value).toBe('m-a')
  })

  it('edit initialises checkboxes and default from the saved models and keeps the key', async () => {
    updateMock.mockResolvedValue(provider)
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Edit the platform key “AITunnel main”' }))

    // Existing models shown as checked checkboxes, default within them.
    expect((screen.getByLabelText('model-a') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('model-b') as HTMLInputElement).checked).toBe(true)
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
          default_model: 'model-a',
          enabled: true,
        }),
      ),
    )
    expect(updateMock.mock.calls[0][1].api_key).toBeUndefined()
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
