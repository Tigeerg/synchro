import { describe, expect, it } from 'vitest'
import {
  canSeeOwnerDiagnostics,
  DIAGNOSTICS_STALE_MS,
  formatBytes,
  formatLoadAverage,
  formatPercent,
  formatUpdatedAgo,
  formatUptime,
  isDiagnosticsStale,
  loadHintText,
  LOG_SERVICES,
  updatedAgeSeconds,
  validLogService,
} from './diagnostics'

describe('canSeeOwnerDiagnostics', () => {
  it('is true for the platform owner', () => {
    expect(canSeeOwnerDiagnostics({ is_owner: true })).toBe(true)
  })

  it('is false for a regular user', () => {
    expect(canSeeOwnerDiagnostics({ is_owner: false })).toBe(false)
  })

  it('is false when the flag is missing or there is no user', () => {
    expect(canSeeOwnerDiagnostics({})).toBe(false)
    expect(canSeeOwnerDiagnostics(null)).toBe(false)
  })
})

describe('log services', () => {
  it('offers backend, web and caddy', () => {
    expect(LOG_SERVICES).toEqual(['backend', 'web', 'caddy'])
  })

  it('accepts a known service and rejects anything else', () => {
    expect(validLogService('backend')).toBe('backend')
    expect(validLogService('caddy')).toBe('caddy')
    expect(validLogService('docker')).toBeNull()
    expect(validLogService(null)).toBeNull()
    expect(validLogService('')).toBeNull()
  })
})

describe('formatBytes', () => {
  it('renders zero and invalid sizes as 0 B', () => {
    expect(formatBytes(0, 'en')).toBe('0 B')
    expect(formatBytes(-5, 'en')).toBe('0 B')
    expect(formatBytes(Number.NaN, 'en')).toBe('0 B')
  })

  it('uses one decimal below the next decimal unit', () => {
    expect(formatBytes(1536, 'en')).toBe('1.5 KB')
    expect(formatBytes(2.3 * 1e9, 'en').replace(/\s+/g, ' ')).toMatch(/GB/)
  })

  it('drops the decimal for large amounts in the current unit', () => {
    expect(formatBytes(188 * 1e6, 'en')).toBe('188 MB')
  })

  it('formats the number for the requested locale', () => {
    expect(formatBytes(1536, 'de').replace(/\s+/g, ' ')).toBe('1,5 KB')
  })
})

describe('formatPercent', () => {
  it('covers half usage and clamps overflow to 100%', () => {
    expect(formatPercent(50, 100)).toBe('50%')
    expect(formatPercent(250, 500)).toBe('50%')
    expect(formatPercent(300, 200)).toBe('100%')
  })

  it('returns 0% when total is missing or zero', () => {
    expect(formatPercent(10, 0)).toBe('0%')
    expect(formatPercent(10, Number.NaN)).toBe('0%')
  })
})

describe('formatUptime', () => {
  it('renders zero and invalid as 0m', () => {
    expect(formatUptime(0)).toBe('0m')
    expect(formatUptime(Number.NaN)).toBe('0m')
    expect(formatUptime(-1)).toBe('0m')
  })

  it('keeps only minutes when under an hour', () => {
    expect(formatUptime(95)).toBe('1m')
    expect(formatUptime(45 * 60)).toBe('45m')
  })

  it('composes days, hours and minutes', () => {
    expect(formatUptime(90_000)).toBe('1d 1h')
    expect(formatUptime(2 * 86400 + 3 * 3600 + 4 * 60)).toBe('2d 3h 4m')
  })
})

describe('formatLoadAverage', () => {
  it('joins the three averages for a locale', () => {
    expect(formatLoadAverage([0.5, 0.75, 1.25], 'en')).toBe('0.5 / 0.75 / 1.25')
    expect(formatLoadAverage([0.1, 0.2, 0.3], 'en')).toBe('0.1 / 0.2 / 0.3')
  })
})

describe('isDiagnosticsStale', () => {
  const fresh = { stale: false, collected_at: new Date(Date.now() - 30_000).toISOString() }
  const flagged = { stale: true, collected_at: new Date(Date.now() - 5_000).toISOString() }

  it('is true when the snapshot is explicitly flagged stale', () => {
    expect(isDiagnosticsStale(flagged, Date.now())).toBe(true)
  })

  it('is true when collected_at is older than the staleness window', () => {
    const old = {
      stale: false,
      collected_at: new Date(Date.now() - DIAGNOSTICS_STALE_MS - 1000).toISOString(),
    }
    expect(isDiagnosticsStale(old, Date.now())).toBe(true)
  })

  it('is true when collected_at is unparsable', () => {
    expect(isDiagnosticsStale({ stale: false, collected_at: 'not-a-date' }, Date.now())).toBe(true)
  })

  it('is false for a recent snapshot', () => {
    expect(isDiagnosticsStale(fresh, Date.now())).toBe(false)
  })
})

describe('updatedAgeSeconds', () => {
  const collected = new Date(Date.UTC(2026, 0, 1, 0, 0, 0)).getTime()

  it('returns whole seconds since collected_at', () => {
    expect(updatedAgeSeconds('2026-01-01T00:00:00.000Z', collected + 10_500)).toBe(10)
  })

  it('never returns a negative age for future timestamps', () => {
    expect(updatedAgeSeconds('2026-01-01T00:00:00.000Z', collected - 5000)).toBe(0)
  })

  it('returns 0 for an unparsable timestamp', () => {
    expect(updatedAgeSeconds('not-a-date', Date.now())).toBe(0)
  })
})

describe('formatUpdatedAgo', () => {
  it('pluralizes seconds in Russian', () => {
    expect(formatUpdatedAgo(1, 'ru')).toBe('Обновлено 1 секунду назад')
    expect(formatUpdatedAgo(3, 'ru')).toBe('Обновлено 3 секунды назад')
    expect(formatUpdatedAgo(5, 'ru')).toBe('Обновлено 5 секунд назад')
  })

  it('pluralizes seconds in English', () => {
    expect(formatUpdatedAgo(1, 'en')).toBe('Updated 1 second ago')
    expect(formatUpdatedAgo(5, 'en')).toBe('Updated 5 seconds ago')
  })

  it('clamps negative values to zero', () => {
    expect(formatUpdatedAgo(-3, 'en')).toBe('Updated 0 seconds ago')
  })
})

describe('loadHintText', () => {
  it('explains full load in terms of the vCPU count', () => {
    expect(loadHintText(4, 'ru')).toContain('4 vCPU')
    expect(loadHintText(4, 'ru')).toContain('полная загрузка')
    expect(loadHintText(2, 'en')).toContain('2 vCPU')
    expect(loadHintText(2, 'en')).toContain('full load')
  })
})