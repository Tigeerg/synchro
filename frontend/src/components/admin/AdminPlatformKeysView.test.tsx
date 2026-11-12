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

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  createMock.mockReset()
  updateMock.mockReset()
  removeMock.mockReset()
  discoverMock.mockReset()
  listMock.mockResolvedValue({ items: [provider] })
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

  it('creates a key sending the api_key', async () => {
    createMock.mockResolvedValue({ ...provider, id: 'pp-2', name: 'Test key' })
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Add platform key' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test key' } })
    fireEvent.change(screen.getByLabelText('Base URL'), {
      target: { value: 'https://api.test/v1' },
    })
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test-1234' } })
    fireEvent.change(screen.getByLabelText('Models'), {
      target: { value: 'model-a\nmodel-b' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add key' }))

    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Test key',
          kind: 'openai_compatible',
          base_url: 'https://api.test/v1',
          models: ['model-a', 'model-b'],
          default_model: 'model-a',
          api_key: 'sk-test-1234',
          enabled: true,
        }),
      ),
    )
  })

  it('edit keeps the existing key when the key field is left empty', async () => {
    updateMock.mockResolvedValue(provider)
    render(<AdminPlatformKeysView />)
    await screen.findByText('AITunnel main')

    fireEvent.click(screen.getByRole('button', { name: 'Edit the platform key “AITunnel main”' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Renamed key' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        'pp-1',
        expect.objectContaining({
          name: 'Renamed key',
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
