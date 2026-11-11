import { describe, expect, it } from 'vitest'
import type { ImageModel } from '../api/types'
import { formatImageModelPrice, sortImageModelsByPrice } from './imageModels'

function model(id: string, price: number | null, name = id): ImageModel {
  return { id, name, price_rub: price }
}

describe('sortImageModelsByPrice', () => {
  it('keeps unpriced models last regardless of input order', () => {
    const items = [model('c', null), model('a', 2), model('b', 0.4)]
    const sorted = sortImageModelsByPrice(items)
    expect(sorted.map((item) => item.id)).toEqual(['b', 'a', 'c'])
  })

  it('orders priced models ascending by price', () => {
    const items = [model('x', 5), model('y', 0.1), model('z', 1)]
    expect(sortImageModelsByPrice(items).map((item) => item.id)).toEqual([
      'y',
      'z',
      'x',
    ])
  })

  it('breaks price ties by name', () => {
    const items = [model('beta', 1), model('alpha', 1)]
    expect(sortImageModelsByPrice(items).map((item) => item.id)).toEqual([
      'alpha',
      'beta',
    ])
  })

  it('breaks unpriced ties by name and does not mutate the input', () => {
    const items = [model('zeta', null), model('alpha', null)]
    const sorted = sortImageModelsByPrice(items)
    expect(sorted.map((item) => item.id)).toEqual(['alpha', 'zeta'])
    expect(items.map((item) => item.id)).toEqual(['zeta', 'alpha'])
  })

  it('handles an empty list', () => {
    expect(sortImageModelsByPrice([])).toEqual([])
  })
})

describe('formatImageModelPrice', () => {
  it('formats a small price with a Russian comma', () => {
    expect(formatImageModelPrice(0.4)).toBe('0,40 ₽/img')
  })

  it('keeps two decimals', () => {
    expect(formatImageModelPrice(1.5)).toBe('1,50 ₽/img')
  })

  it('rounds to two decimals', () => {
    expect(formatImageModelPrice(2.345)).toBe('2,35 ₽/img')
  })

  it('returns null for unpriced models', () => {
    expect(formatImageModelPrice(null)).toBeNull()
  })

  it('returns null for non-finite numbers', () => {
    expect(formatImageModelPrice(Number.NaN)).toBeNull()
    expect(formatImageModelPrice(Number.POSITIVE_INFINITY)).toBeNull()
  })
})
