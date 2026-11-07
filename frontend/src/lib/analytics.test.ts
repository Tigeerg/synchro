import { describe, expect, it } from 'vitest'
import {
  barRatio,
  canSeeOwnerAnalytics,
  formatTokens,
  sortByCostDesc,
  sumTokens,
  userName,
} from './analytics'

describe('canSeeOwnerAnalytics', () => {
  it('is true for the platform owner', () => {
    expect(canSeeOwnerAnalytics({ is_owner: true })).toBe(true)
  })

  it('is false for a regular user', () => {
    expect(canSeeOwnerAnalytics({ is_owner: false })).toBe(false)
  })

  it('is false when the flag is missing (older backend)', () => {
    expect(canSeeOwnerAnalytics({})).toBe(false)
  })

  it('is false when there is no user', () => {
    expect(canSeeOwnerAnalytics(null)).toBe(false)
  })
})

describe('sumTokens', () => {
  it('adds input and output', () => {
    expect(sumTokens(100, 250)).toBe(350)
  })

  it('treats non-finite parts as zero', () => {
    expect(sumTokens(Number.NaN, 10)).toBe(10)
    expect(sumTokens(5, Infinity)).toBe(5)
  })
})

describe('barRatio', () => {
  it('scales a value to its share of the max', () => {
    expect(barRatio(50, 100)).toBe(0.5)
  })

  it('is 1 for the max value', () => {
    expect(barRatio(100, 100)).toBe(1)
  })

  it('is 0 when the max is not positive', () => {
    expect(barRatio(50, 0)).toBe(0)
    expect(barRatio(50, -1)).toBe(0)
  })

  it('clamps out-of-range values', () => {
    expect(barRatio(-5, 100)).toBe(0)
    expect(barRatio(150, 100)).toBe(1)
  })
})

describe('sortByCostDesc', () => {
  const rows = [
    { name: 'alpha', cost: 2 },
    { name: 'beta', cost: 10 },
    { name: 'gamma', cost: 2 },
  ]

  it('sorts by cost descending then by name ascending', () => {
    const sorted = sortByCostDesc(
      rows,
      (row) => row.cost,
      (row) => row.name,
    )
    expect(sorted.map((row) => row.name)).toEqual(['beta', 'alpha', 'gamma'])
  })

  it('does not mutate the input', () => {
    const copy = [...rows]
    sortByCostDesc(rows, (row) => row.cost, (row) => row.name)
    expect(rows).toEqual(copy)
  })
})

describe('formatTokens', () => {
  it('formats compact token counts', () => {
    expect(formatTokens(1500, 'en')).toBe('1.5K')
  })

  it('renders zero for invalid values', () => {
    expect(formatTokens(Number.NaN)).toBe('0')
  })
})

describe('userName', () => {
  it('prefers a real display name', () => {
    expect(userName('a@b.c', 'Alex')).toBe('Alex')
  })

  it('falls back to the email when the display name is empty', () => {
    expect(userName('a@b.c', '')).toBe('a@b.c')
    expect(userName('a@b.c', '   ')).toBe('a@b.c')
  })
})