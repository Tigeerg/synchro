import { describe, expect, it } from 'vitest'
import type { DiscoveredModel } from '../api/types'
import {
  filterDiscoveredModels,
  formatModelPrice,
  isSelectableModel,
  modelCapability,
  modelCapabilityKey,
  modelCategoryKey,
  modelPriceValue,
  sortDiscoveredModels,
} from './modelDiscovery'

function model(partial: Partial<DiscoveredModel> & { id: string }): DiscoveredModel {
  return {
    id: partial.id,
    provider: partial.provider ?? null,
    category: partial.category ?? 'chat',
    selectable: partial.selectable ?? true,
    price_unit: partial.price_unit ?? null,
    input_price: partial.input_price ?? null,
    output_price: partial.output_price ?? null,
    price_from: partial.price_from ?? null,
    price_to: partial.price_to ?? null,
  }
}

describe('filterDiscoveredModels', () => {
  it('keeps only selectable models by default', () => {
    const items = [
      model({ id: 'chat-model' }),
      model({ id: 'image-model', category: 'images', selectable: false }),
    ]
    expect(filterDiscoveredModels(items, false).map((item) => item.id)).toEqual(['chat-model'])
  })

  it('returns every model in the all-models mode', () => {
    const items = [
      model({ id: 'chat-model' }),
      model({ id: 'image-model', category: 'images', selectable: false }),
    ]
    expect(filterDiscoveredModels(items, true).map((item) => item.id)).toEqual([
      'chat-model',
      'image-model',
    ])
  })
})

describe('isSelectableModel', () => {
  it('treats a missing flag as selectable for older payloads', () => {
    expect(isSelectableModel(model({ id: 'a' }))).toBe(true)
    expect(isSelectableModel(model({ id: 'b', selectable: false }))).toBe(false)
  })
})

describe('modelCapability', () => {
  it('defaults missing inputs/outputs to text capabilities', () => {
    expect(modelCapability(model({ id: 'a' }))).toBe('text')
    expect(modelCapability({ ...model({ id: 'a' }), inputs: [], outputs: [] })).toBe('text')
  })

  it('derives image generation from image outputs even with text input', () => {
    expect(
      modelCapability({ ...model({ id: 'a' }), inputs: ['text'], outputs: ['image'] }),
    ).toBe('image')
  })

  it('derives multimodal from image inputs', () => {
    expect(
      modelCapability({ ...model({ id: 'a' }), inputs: ['text', 'image'], outputs: ['text'] }),
    ).toBe('multimodal')
  })

  it('derives text from text inputs without image outputs', () => {
    expect(
      modelCapability({ ...model({ id: 'a' }), inputs: ['text'], outputs: ['text'] }),
    ).toBe('text')
  })

  it('derives other when neither text nor image input is present', () => {
    expect(
      modelCapability({ ...model({ id: 'a' }), inputs: ['video'], outputs: ['video'] }),
    ).toBe('other')
  })
})

describe('modelCapabilityKey', () => {
  it('returns the providers.capability label key', () => {
    expect(modelCapabilityKey('text')).toBe('providers.capability.text')
    expect(modelCapabilityKey('multimodal')).toBe('providers.capability.multimodal')
    expect(modelCapabilityKey('image')).toBe('providers.capability.image')
    expect(modelCapabilityKey('other')).toBe('providers.capability.other')
  })
})

describe('modelCategoryKey', () => {
  it('has no badge for chat models', () => {
    expect(modelCategoryKey(model({ id: 'a', category: 'chat' }))).toBeNull()
    expect(modelCategoryKey({ ...model({ id: 'a' }), category: null })).toBeNull()
  })

  it('points non-chat models at their category key', () => {
    expect(modelCategoryKey(model({ id: 'a', category: 'images' }))).toBe(
      'providers.form.categories.images',
    )
  })
})

describe('modelPriceValue', () => {
  it('prefers price_from, then input_price, then output_price', () => {
    expect(modelPriceValue(model({ id: 'a', price_from: 5, input_price: 10 }))).toBe(5)
    expect(modelPriceValue(model({ id: 'a', input_price: 10, output_price: 20 }))).toBe(10)
    expect(modelPriceValue(model({ id: 'a', output_price: 20 }))).toBe(20)
  })

  it('returns null when no price is known', () => {
    expect(modelPriceValue(model({ id: 'a' }))).toBeNull()
  })
})

describe('formatModelPrice', () => {
  it('formats both input and output prices as a slash pair', () => {
    expect(formatModelPrice(12, 34)).toBe('12/34 ₽')
  })

  it('rounds fractional prices and strips trailing zeros', () => {
    expect(formatModelPrice(2.5, 1.25)).toBe('2.5/1.25 ₽')
    expect(formatModelPrice(3, 0)).toBe('3/0 ₽')
  })

  it('shows an em dash for a missing side', () => {
    expect(formatModelPrice(12, null)).toBe('12/— ₽')
    expect(formatModelPrice(null, 34)).toBe('—/34 ₽')
  })

  it('returns null when no price is known', () => {
    expect(formatModelPrice(null, null)).toBeNull()
    expect(formatModelPrice(undefined, undefined)).toBeNull()
  })

  it('treats non-finite values as missing', () => {
    expect(formatModelPrice(Number.POSITIVE_INFINITY, 1)).toBe('—/1 ₽')
  })
})

describe('sortDiscoveredModels', () => {
  it('sorts by name in the default mode', () => {
    const items = [model({ id: 'zeta' }), model({ id: 'alpha' }), model({ id: 'mid' })]
    expect(sortDiscoveredModels(items, 'name').map((item) => item.id)).toEqual([
      'alpha',
      'mid',
      'zeta',
    ])
  })

  it('sorts cheap first and keeps unpriced models last', () => {
    const items = [
      model({ id: 'expensive', input_price: 100 }),
      model({ id: 'unknown' }),
      model({ id: 'cheap', input_price: 2 }),
    ]
    expect(sortDiscoveredModels(items, 'cheap').map((item) => item.id)).toEqual([
      'cheap',
      'expensive',
      'unknown',
    ])
  })

  it('sorts expensive first and keeps unpriced models last', () => {
    const items = [
      model({ id: 'expensive', input_price: 100 }),
      model({ id: 'unknown' }),
      model({ id: 'cheap', input_price: 2 }),
    ]
    expect(sortDiscoveredModels(items, 'expensive').map((item) => item.id)).toEqual([
      'expensive',
      'cheap',
      'unknown',
    ])
  })

  it('breaks equal prices by name and keeps unpriced models together', () => {
    const items = [
      model({ id: 'beta', input_price: 7 }),
      model({ id: 'alpha', input_price: 7 }),
      model({ id: 'gamma' }),
      model({ id: 'delta' }),
    ]
    expect(sortDiscoveredModels(items, 'cheap').map((item) => item.id)).toEqual([
      'alpha',
      'beta',
      'delta',
      'gamma',
    ])
  })
})
