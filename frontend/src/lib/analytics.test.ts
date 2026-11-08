import { describe, expect, it } from 'vitest'
import type { AnalyticsUser } from '../api/types'
import {
  nearestAnalyticsDays,
  quotaLevel,
  quotaRatio,
  sortClientsByCost,
  topClients,
} from './analytics'

function user(id: string, email: string, cost: number, input: number, output: number): AnalyticsUser {
  return {
    user_id: id,
    email,
    display_name: '',
    conversations: 0,
    messages: 0,
    input_tokens: input,
    output_tokens: output,
    cost_rub: cost,
    last_activity: null,
  }
}

describe('sortClientsByCost', () => {
  it('sorts by spend descending', () => {
    const rows = sortClientsByCost([
      user('a', 'a@x.io', 5, 1, 1),
      user('b', 'b@x.io', 20, 1, 1),
      user('c', 'c@x.io', 10, 1, 1),
    ])
    expect(rows.map((row) => row.email)).toEqual(['b@x.io', 'c@x.io', 'a@x.io'])
  })

  it('breaks cost ties by tokens, then by name', () => {
    const rows = sortClientsByCost([
      user('a', 'a@x.io', 10, 100, 100),
      user('b', 'b@x.io', 10, 10, 10),
      user('c', 'c@x.io', 10, 100, 100),
    ])
    // a and c have 200 tokens each, b has 20; among the ties name asc wins.
    expect(rows.map((row) => row.email)).toEqual(['a@x.io', 'c@x.io', 'b@x.io'])
  })
})

describe('topClients', () => {
  it('returns the top 5 by spend', () => {
    const rows = Array.from({ length: 8 }, (_, i) =>
      user(`u${i}`, `u${i}@x.io`, i, 1, 1),
    )
    const top = topClients(rows, 5)
    expect(top.map((row) => row.email)).toEqual([
      'u7@x.io',
      'u6@x.io',
      'u5@x.io',
      'u4@x.io',
      'u3@x.io',
    ])
  })

  it('defaults to 5 and handles fewer rows', () => {
    expect(topClients([user('a', 'a@x.io', 1, 1, 1)])).toHaveLength(1)
  })
})

describe('nearestAnalyticsDays', () => {
  it('maps short-hour periods to one day and the week to seven', () => {
    expect(nearestAnalyticsDays(1)).toBe(1)
    expect(nearestAnalyticsDays(6)).toBe(1)
    expect(nearestAnalyticsDays(24)).toBe(1)
    expect(nearestAnalyticsDays(168)).toBe(7)
  })
})

describe('quotaRatio', () => {
  it('returns null when there is no limit', () => {
    expect(quotaRatio(100, null)).toBeNull()
    expect(quotaRatio(100, undefined)).toBeNull()
    expect(quotaRatio(100, 0)).toBeNull()
    expect(quotaRatio(100, -5)).toBeNull()
  })

  it('caps negative usage at zero', () => {
    expect(quotaRatio(-10, 100)).toBe(0)
  })

  it('computes the share of usage', () => {
    expect(quotaRatio(80, 100)).toBeCloseTo(0.8)
    expect(quotaRatio(100, 100)).toBeCloseTo(1)
    expect(quotaRatio(120, 100)).toBeCloseTo(1.2)
  })
})

describe('quotaLevel', () => {
  it('returns null without a limit', () => {
    expect(quotaLevel(500, null)).toBeNull()
  })

  it('labels ok below 80%, near at 80%+ and exceeded at 100%+', () => {
    expect(quotaLevel(50, 100)).toBe('ok')
    expect(quotaLevel(79, 100)).toBe('ok')
    expect(quotaLevel(80, 100)).toBe('near')
    expect(quotaLevel(99, 100)).toBe('near')
    expect(quotaLevel(100, 100)).toBe('exceeded')
    expect(quotaLevel(150, 100)).toBe('exceeded')
  })
})