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

describe('ModelDiscovery category filter', () => {
  it('loads models and shows all by default', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() =>
      expect(screen.getByText('text-model')).toBeDefined(),
    )
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.getByText('art-model')).toBeDefined()
  })

  it('narrows the visible models by the selected category', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('text-model')).toBeDefined())

    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.categoryImages') }))
    expect(screen.getByText('art-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
    expect(screen.queryByText('vision-model')).toBeNull()

    fireEvent.click(
      screen.getByRole('button', { name: i18n.t('providers.form.categoryMultimodal') }),
    )
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
    expect(screen.queryByText('art-model')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.categoryAll') }))
    expect(screen.getByText('text-model')).toBeDefined()
    expect(screen.getByText('vision-model')).toBeDefined()
    expect(screen.getByText('art-model')).toBeDefined()
  })

  it('shows capability icons per row instead of text badges', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('vision-model')).toBeDefined())

    // The multimodal chat model must not carry the old "sees images" eye icon.
    expect(screen.queryByLabelText(i18n.t('providers.form.seesImages'))).toBeNull()

    // Each row now shows input→output capability icons (aria-label on the group).
    const capabilityIn = (id: string): boolean => {
      const rowEl = screen.getByText(id).closest('label')
      return Boolean(rowEl?.querySelector('[data-testid="model-capabilities"]'))
    }
    expect(capabilityIn('vision-model')).toBe(true)
    expect(capabilityIn('text-model')).toBe(true)
    expect(capabilityIn('art-model')).toBe(true)
  })

  it('reveals non-selectable image models when the image category is chosen', async () => {
    // Real discovery marks image models selectable=false, so the default
    // "chat only" view hides them; picking "Изображения" must show them
    // (regression: "Ничего не найдено по фильтру").
    discoverModelsMock.mockResolvedValue({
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
          id: 'art-model',
          provider: null,
          category: 'images',
          selectable: false,
          price_unit: 'image',
          input_price: null,
          output_price: null,
          price_from: 0.4,
          price_to: 0.4,
          inputs: ['text'],
          outputs: ['image'],
        },
      ],
    })
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('text-model')).toBeDefined())

    // Chat-only default hides the non-selectable image model.
    expect(screen.queryByText('art-model')).toBeNull()

    // Selecting the image category reveals it (bypasses the chat-only filter).
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.categoryImages') }))
    expect(screen.getByText('art-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
  })
})
