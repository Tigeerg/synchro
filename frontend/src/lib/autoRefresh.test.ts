import { describe, expect, it } from 'vitest'
import { nextRefreshDelay, shouldAutoRefresh } from './autoRefresh'

const PERIOD = 30_000
const T0 = 1_000_000

function base(overrides: Partial<Parameters<typeof shouldAutoRefresh>[0]> = {}) {
  return {
    running: true,
    visible: true,
    inFlight: false,
    lastRunAt: T0,
    now: T0 + 29_000,
    periodMs: PERIOD,
    ...overrides,
  }
}

describe('shouldAutoRefresh', () => {
  it('refreshes once the interval has elapsed', () => {
    expect(shouldAutoRefresh(base())).toBe(false)
    expect(shouldAutoRefresh(base({ now: T0 + PERIOD }))).toBe(true)
    expect(shouldAutoRefresh(base({ now: T0 + PERIOD + 1 }))).toBe(true)
  })

  it('never fires while paused', () => {
    expect(shouldAutoRefresh(base({ running: false, now: T0 + PERIOD }))).toBe(false)
  })

  it('never fires while the tab is hidden', () => {
    expect(shouldAutoRefresh(base({ visible: false, now: T0 + PERIOD }))).toBe(false)
  })

  it('refuses while a fetch is already in flight (no overlap)', () => {
    expect(shouldAutoRefresh(base({ inFlight: true, now: T0 + PERIOD }))).toBe(false)
  })

  it('fires immediately on return to a visible tab after a long pause', () => {
    expect(
      shouldAutoRefresh(base({ lastRunAt: T0, now: T0 + 5 * PERIOD, visible: true })),
    ).toBe(true)
  })
})

describe('nextRefreshDelay', () => {
  it('returns the remaining ms until the next tick', () => {
    expect(nextRefreshDelay(base())).toBe(1000)
    expect(nextRefreshDelay(base({ now: T0 + PERIOD }))).toBe(0)
  })

  it('is null while paused or hidden', () => {
    expect(nextRefreshDelay(base({ running: false }))).toBe(null)
    expect(nextRefreshDelay(base({ visible: false }))).toBe(null)
  })

  it('is 0 before the first run', () => {
    expect(nextRefreshDelay(base({ lastRunAt: 0 }))).toBe(0)
  })
})