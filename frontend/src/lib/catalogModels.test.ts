import { describe, expect, it } from 'vitest'
import type { CatalogModel } from '../api/types'
import { formatCatalogModelPrice } from './catalogModels'

function model(overrides: Partial<CatalogModel> = {}): CatalogModel {
  return {
    id: 'm',
    name: 'M',
    category: 'text',
    price_unit: null,
    price_from: null,
    price_to: null,
    vision: true,
    ...overrides,
  }
}

describe('formatCatalogModelPrice', () => {
  it('returns null when there is no price', () => {
    expect(formatCatalogModelPrice(model())).toBeNull()
  })

  it('renders from–to with the unit', () => {
    expect(
      formatCatalogModelPrice(model({ price_unit: '₽/1M', price_from: 0.25, price_to: 1 })),
    ).toBe('0,25–1 ₽/1M')
  })

  it('renders a single bound (from only)', () => {
    expect(formatCatalogModelPrice(model({ price_from: 2.5 }))).toBe('2,5')
  })

  it('renders a single bound (to only)', () => {
    expect(formatCatalogModelPrice(model({ price_to: 3 }))).toBe('3')
  })
})
