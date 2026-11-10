import { describe, expect, it } from 'vitest'
import {
  contextPercent,
  contextTone,
  formatFillPercent,
  formatTokens,
  LOW_FILL_PERCENT,
  HIGH_FILL_PERCENT,
} from './contextWindow'

describe('formatTokens', () => {
  it('compacts token counts to the English K/M style from the contract', () => {
    expect(formatTokens(1200)).toBe('1.2K')
    expect(formatTokens(12000)).toBe('12K')
    expect(formatTokens(128000)).toBe('128K')
    expect(formatTokens(1000000)).toBe('1M')
  })

  it('falls back to zero for missing, negative or non-finite values', () => {
    expect(formatTokens(0)).toBe('0')
    expect(formatTokens(-5)).toBe('0')
    expect(formatTokens(Number.NaN)).toBe('0')
    expect(formatTokens(Number.POSITIVE_INFINITY)).toBe('0')
  })
})

describe('contextPercent', () => {
  it('computes used/limit*100', () => {
    expect(contextPercent(9, 90)).toBe(10)
    expect(contextPercent(12800, 128000)).toBeCloseTo(10)
  })

  it('clamps to 0..100', () => {
    expect(contextPercent(0, 128000)).toBe(0)
    expect(contextPercent(200, 100)).toBe(100)
  })

  it('returns 0 when the limit is unusable', () => {
    expect(contextPercent(10, 0)).toBe(0)
    expect(contextPercent(10, -1)).toBe(0)
    expect(contextPercent(10, Number.NaN)).toBe(0)
  })
})

describe('formatFillPercent', () => {
  it('rounds to one decimal and clamps', () => {
    expect(formatFillPercent(9.37)).toBe('9.4')
    expect(formatFillPercent(9)).toBe('9')
    expect(formatFillPercent(92)).toBe('92')
    expect(formatFillPercent(120)).toBe('100')
    expect(formatFillPercent(-3)).toBe('0')
  })
})

describe('contextTone', () => {
  it('is green below 60%, amber from 60 to 85%, red above 85%', () => {
    expect(contextTone(LOW_FILL_PERCENT - 1)).toBe('ok')
    expect(contextTone(LOW_FILL_PERCENT)).toBe('warn')
    expect(contextTone(70)).toBe('warn')
    expect(contextTone(HIGH_FILL_PERCENT)).toBe('warn')
    expect(contextTone(HIGH_FILL_PERCENT + 1)).toBe('danger')
    expect(contextTone(100)).toBe('danger')
  })
})