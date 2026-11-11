// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ModelDiscoveryResult } from '../../api/types'
import i18n from '../../i18n'
import { ModelDiscovery } from './ModelDiscovery'

const discoverModelsMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  providerProfilesApi: {
    discoverModels: (...args: unknown[]) => discoverModelsMock(...args),
  },
}))

function result(): ModelDiscoveryResult {
  return {
    models: [],
    items: [
      {
        id: 'text-model',
        provider: null,
        category: 'chat',
        selectable: true,
        price_unit: null,
        input_price: null,
        output_price: null,
        inputs: ['text'],
        outputs: ['text'],
      },
      {
        id: 'vision-model',
        provider: null,
        category: 'chat',
        selectable: true,
        price_unit: null,
        input_price: null,
        output_price: null,
        inputs: ['text', 'image'],
        outputs: ['text'],
      },
      {
        id: 'art-model',
        provider: null,
        category: 'images',
        selectable: true,
        price_unit: null,
        input_price: null,
        output_price: null,
        inputs: ['text'],
        outputs: ['image'],
      },
    ],
  }
}

function renderDiscovery(): void {
  render(
    <ModelDiscovery
      kind="openai_compatible"
      baseUrl="https://api.example.com/v1"
      apiKey="secret"
      profile={null}
      selectedModels={[]}
      onChange={() => {}}
    />,
  )
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  discoverModelsMock.mockReset()
  discoverModelsMock.mockResolvedValue(result())
})

describe('ModelDiscovery capability filter', () => {
  it('loads models and shows all by default', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() =>
      expect(screen.getByText('text-model')).toBeDefined(),
    )
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.getByText('art-model')).toBeDefined()
  })

  it('narrows the visible models by selected capability', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('text-model')).toBeDefined())

    fireEvent.click(
      screen.getByRole('button', { name: i18n.t('providers.capability.image') }),
    )
    expect(screen.getByText('art-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
    expect(screen.queryByText('vision-model')).toBeNull()

    fireEvent.click(
      screen.getByRole('button', { name: i18n.t('providers.capability.multimodal') }),
    )
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
    expect(screen.queryByText('art-model')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.capabilityAll') }))
    expect(screen.getByText('text-model')).toBeDefined()
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.getByText('art-model')).toBeDefined()
  })

  it('shows a capability badge for multimodal and image models', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('vision-model')).toBeDefined())
    // The label appears both in the filter control and as the row badge.
    expect(screen.getAllByText(i18n.t('providers.capability.multimodal')).length).toBeGreaterThan(1)
    expect(screen.getAllByText(i18n.t('providers.capability.image')).length).toBeGreaterThan(1)
  })
})
