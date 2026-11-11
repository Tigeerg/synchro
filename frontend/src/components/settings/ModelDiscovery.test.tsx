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

  it('groups chat models under Текст and shows a vision icon on multimodal ones', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('vision-model')).toBeDefined())

    // "Текст" / "Text" group holds the chat models; image models are its own group.
    // The label also shows up as a per-row category badge, so expect at least one.
    expect(screen.getAllByText(i18n.t('providers.form.categoryText')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(i18n.t('providers.form.categoryImages')).length).toBeGreaterThan(0)

    // The multimodal chat model carries the "sees images" eye icon.
    expect(screen.getByLabelText(i18n.t('providers.form.seesImages'))).toBeDefined()
  })

  it('does not add a vision icon to plain text models', async () => {
    renderDiscovery()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.form.discoverButton') }))
    await waitFor(() => expect(screen.getByText('text-model')).toBeDefined())
    const bucket = screen.getByText('text-model').closest('label')
    expect(bucket?.querySelector('[aria-label]')).toBeNull()
  })

  it('reveals non-selectable image models when the image capability is chosen', async () => {
    // Real discovery marks image models selectable=false, so the default
    // "chat only" view hides them; picking "Генерация изображений" must show
    // them (regression: "Ничего не найдено по фильтру").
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

    // Selecting the image capability reveals it (bypasses the chat-only filter).
    fireEvent.click(screen.getByRole('button', { name: i18n.t('providers.capability.image') }))
    expect(screen.getByText('art-model')).toBeDefined()
    expect(screen.queryByText('text-model')).toBeNull()
  })
})
