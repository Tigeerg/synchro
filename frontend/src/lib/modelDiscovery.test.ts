import { describe, expect, it } from 'vitest'
import type { DiscoveredModel } from '../api/types'
import {
  DISCOVERY_CATEGORY5_ORDER,
  discoveryCategory5,
  discoveryCategory5Key,
  discoveryPool,
  filterDiscoveredModels,
  formatModelPrice,
  isSelectableModel,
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

describe('discoveryCategory5', () => {
  it('routes chat models without image input to text', () => {
    expect(discoveryCategory5(model({ id: 'a', category: 'chat' }))).toBe('text')
    expect(discoveryCategory5(model({ id: 'a', category: 'text' }))).toBe('text')
  })

  it('routes chat models that accept image input to multimodal', () => {
    expect(
      discoveryCategory5({ ...model({ id: 'a', category: 'chat' }), inputs: ['text', 'image'] }),
    ).toBe('multimodal')
  })

  it('routes image / video / audio categories', () => {
    expect(discoveryCategory5(model({ id: 'a', category: 'images' }))).toBe('images')
    expect(discoveryCategory5(model({ id: 'a', category: 'image' }))).toBe('images')
    expect(discoveryCategory5(model({ id: 'a', category: 'videos' }))).toBe('videos')
    expect(discoveryCategory5(model({ id: 'a', category: 'transcriptions' }))).toBe('audio')
    expect(discoveryCategory5(model({ id: 'a', category: 'speech' }))).toBe('audio')
    expect(discoveryCategory5(model({ id: 'a', category: 'tts' }))).toBe('audio')
  })

  it('routes unknown categories to other', () => {
    expect(discoveryCategory5(model({ id: 'a', category: 'embeddings' }))).toBe('other')
    expect(discoveryCategory5(model({ id: 'a', category: 'rerank' }))).toBe('other')
  })

  it('defaults a missing category to text', () => {
    expect(discoveryCategory5(model({ id: 'a', category: '' }))).toBe('text')
    expect(discoveryCategory5(model({ id: 'a' }))).toBe('text')
  })
})

describe('discoveryCategory5Key', () => {
  it('maps every 5-category to the shared providers.form label keys', () => {
    expect(discoveryCategory5Key('text')).toBe('providers.form.categoryText')
    expect(discoveryCategory5Key('images')).toBe('providers.form.categoryImages')
    expect(discoveryCategory5Key('videos')).toBe('providers.form.categoryVideos')
    expect(discoveryCategory5Key('multimodal')).toBe('providers.form.categoryMultimodal')
    expect(discoveryCategory5Key('audio')).toBe('providers.form.categorySpeech')
    expect(discoveryCategory5Key('other')).toBe('providers.form.categoryOther')
  })
})

describe('discoveryPool', () => {
  it('routes text and multimodal to the chat pool', () => {
    expect(discoveryPool('text')).toBe('text')
    expect(discoveryPool('multimodal')).toBe('text')
  })

  it('routes images / videos / audio to their category pools', () => {
    expect(discoveryPool('images')).toBe('images')
    expect(discoveryPool('videos')).toBe('videos')
    expect(discoveryPool('audio')).toBe('audio')
  })

  it('returns null for other (not togglable)', () => {
    expect(discoveryPool('other')).toBeNull()
  })

  it('lists the five togglable categories in picker order', () => {
    expect(DISCOVERY_CATEGORY5_ORDER).toEqual([
      'text',
      'images',
      'videos',
      'multimodal',
      'audio',
    ])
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
