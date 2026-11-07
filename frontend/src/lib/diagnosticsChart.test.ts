import { describe, expect, it } from 'vitest'
import type { DiagnosticsContainer, DiagnosticsSample } from '../api/types'
import {
  buildPolyline,
  chartX,
  chartY,
  computePeaks,
  formatChartAxisTime,
  formatCpuPercent,
  formatLoadPercent,
  formatTooltipTime,
  formatValueLabel,
  HISTORY_HOURS,
  loadPercent,
  loadPercentDomain,
  maxContainerCpu,
  nearestIndexFromFraction,
  percentValue,
  periodLabelKey,
  pointsForHours,
  resolveDomain,
  selectTickIndices,
  targetTicksForHours,
} from './diagnosticsChart'

const T = '2026-01-01T00:00:00.000Z'

function sample(overrides: Partial<DiagnosticsSample>): DiagnosticsSample {
  return {
    t: T,
    cpu_percent: 0,
    load1: 0,
    load5: 0,
    load15: 0,
    cpu_count: 4,
    memory_percent: 0,
    swap_percent: 0,
    disk_percent: 0,
    container_cpu_max: 0,
    ...overrides,
  }
}

const cups: DiagnosticsContainer[] = [
  { name: 'a', cpu_percent: 12.5, memory: '10MiB', state: 'running' },
  { name: 'b', cpu_percent: 81.4, memory: '20MiB', state: 'running' },
  { name: 'c', cpu_percent: Number.NaN, memory: '', state: 'exited' },
]

describe('period selection', () => {
  it('offers 1h, 6h, 24h and 7d', () => {
    expect(HISTORY_HOURS).toEqual([1, 6, 24, 168])
  })

  it('requests a sensible point count per period', () => {
    expect(pointsForHours(1)).toBe(60)
    expect(pointsForHours(6)).toBe(360)
    expect(pointsForHours(24)).toBe(720)
    expect(pointsForHours(168)).toBe(1000)
  })

  it('maps hours to a period label key', () => {
    expect(periodLabelKey(1)).toBe('diagHist.period1h')
    expect(periodLabelKey(168)).toBe('diagHist.period7d')
    expect(periodLabelKey(999)).toBe('diagHist.period24h')
  })
})

describe('percentValue', () => {
  it('returns the clamped share', () => {
    expect(percentValue(50, 100)).toBe(50)
    expect(percentValue(250, 500)).toBe(50)
    expect(percentValue(300, 200)).toBe(100)
  })

  it('returns 0 when total is missing', () => {
    expect(percentValue(10, 0)).toBe(0)
    expect(percentValue(10, Number.NaN)).toBe(0)
  })
})

describe('maxContainerCpu', () => {
  it('takes the highest finite CPU across containers', () => {
    expect(maxContainerCpu(cups)).toBe(81.4)
  })

  it('returns 0 for an empty list', () => {
    expect(maxContainerCpu([])).toBe(0)
  })
})

describe('computePeaks', () => {
  it('returns the max of each metric over the samples', () => {
    const peaks = computePeaks([
      sample({ cpu_percent: 20, load1: 1, memory_percent: 20, container_cpu_max: 30 }),
      sample({ cpu_percent: 77, load1: 2.5, memory_percent: 45, container_cpu_max: 90 }),
      sample({ cpu_percent: 12, load1: 0.5, memory_percent: 10, container_cpu_max: 60 }),
    ])
    expect(peaks.cpu_percent).toBe(77)
    expect(peaks.load1).toBe(2.5)
    expect(peaks.load5).toBe(0)
    expect(peaks.memory_percent).toBe(45)
    expect(peaks.container_cpu_max).toBe(90)
  })

  it('is all zeros for an empty history', () => {
    const peaks = computePeaks([])
    expect(peaks).toEqual({
      cpu_percent: 0,
      load1: 0,
      load5: 0,
      load15: 0,
      memory_percent: 0,
      disk_percent: 0,
      container_cpu_max: 0,
    })
  })
})

describe('point normalization', () => {
  it('maps x across the width and y inverted over the domain', () => {
    const samples = [sample({ load1: 0 }), sample({ load1: 50 }), sample({ load1: 100 })]
    const points = buildPolyline(samples, (s) => s.load1, 100, 100, 100)
      .split(' ')
      .map((pair) => pair.split(',').map(Number))
    expect(points[0][0]).toBeCloseTo(0)
    expect(points[0][1]).toBeCloseTo(100)
    expect(points[1][0]).toBeCloseTo(50)
    expect(points[1][1]).toBeCloseTo(50)
    expect(points[2][0]).toBeCloseTo(100)
    expect(points[2][1]).toBeCloseTo(0)
  })

  it('renders a single sample centered horizontally', () => {
    expect(chartX(0, 1, 100)).toBe(50)
  })

  it('clamps values over the domain and scales the rest', () => {
    expect(chartY(200, 100, 80)).toBe(0)
    expect(chartY(-5, 100, 80)).toBe(80)
    expect(chartY(50, 100, 80)).toBe(40)
  })

  it('returns an empty polyline for no samples', () => {
    expect(buildPolyline([], () => 0, 100, 100, 100)).toBe('')
  })
})

describe('resolveDomain', () => {
  it('is fixed at 100 for percent charts', () => {
    expect(resolveDomain([], [sample({})], 'percent')).toBe(100)
  })

  it('grows with the data and keeps a floor of 1 for load', () => {
    const line = { getValue: (s: DiagnosticsSample) => s.load1 }
    expect(resolveDomain([line], [], 'load')).toBe(1)
    expect(resolveDomain([line], [sample({ load1: 3.4 })], 'load')).toBe(3.4)
  })
})

describe('formatValueLabel', () => {
  it('renders percent and load labels', () => {
    expect(formatValueLabel(80, 'percent', 'en')).toBe('80%')
    expect(formatValueLabel(1.5, 'load', 'en')).toBe('1.5')
  })

  it('handles non-finite values', () => {
    expect(formatValueLabel(Number.NaN, 'percent', 'en')).toBe('0%')
  })
})

describe('formatCpuPercent', () => {
  it('keeps a fractional CPU share and appends %', () => {
    expect(formatCpuPercent(42.3, 'en')).toBe('42.3%')
    expect(formatCpuPercent(100, 'en')).toBe('100%')
    expect(formatCpuPercent(0, 'en')).toBe('0%')
  })

  it('falls back to 0% for non-finite values', () => {
    expect(formatCpuPercent(Number.NaN, 'en')).toBe('0%')
  })
})

describe('CPU percent domain and peak', () => {
  it('keeps the CPU chart domain fixed at 0..100', () => {
    expect(resolveDomain([{ getValue: (s: DiagnosticsSample) => s.cpu_percent }], [sample({ cpu_percent: 200 })], 'percent')).toBe(100)
    expect(resolveDomain([], [], 'percent')).toBe(100)
  })

  it('tracks the CPU peak over samples', () => {
    const peaks = computePeaks([
      sample({ cpu_percent: 15 }),
      sample({ cpu_percent: 88.5 }),
      sample({ cpu_percent: 0 }),
    ])
    expect(peaks.cpu_percent).toBe(88.5)
  })

  it('formats the tooltip CPU value as a percentage', () => {
    expect(formatCpuPercent(73.25, 'en')).toBe('73.25%')
  })
})

describe('formatChartAxisTime', () => {
  it('shows a short time-of-day for periods up to 24h', () => {
    expect(formatChartAxisTime('2026-01-01T13:05:00', 24, 'en')).toMatch(/13:05/)
  })

  it('shows a short date for the 7-day period', () => {
    const label = formatChartAxisTime('2026-01-01T00:00:00.000Z', 168, 'en')
    expect(label).toMatch(/\d\d[/.]\d\d/)
  })
})

describe('formatTooltipTime', () => {
  it('shows a clock time for short periods', () => {
    expect(formatTooltipTime('2026-01-01T13:05:00', 24, 'en')).toMatch(/13:05/)
  })

  it('shows a full date for the 7-day period', () => {
    const label = formatTooltipTime('2026-01-01T00:00:00.000Z', 168, 'en')
    expect(label).toMatch(/2026/)
    expect(label).not.toMatch(/13:05/)
  })
})

describe('nearestIndexFromFraction', () => {
  it('snaps a fraction to the nearest sample index', () => {
    expect(nearestIndexFromFraction(0, 5)).toBe(0)
    expect(nearestIndexFromFraction(0.5, 5)).toBe(2)
    expect(nearestIndexFromFraction(0.9, 5)).toBe(4)
  })

  it('clamps out-of-range fractions', () => {
    expect(nearestIndexFromFraction(-0.2, 5)).toBe(0)
    expect(nearestIndexFromFraction(1.5, 5)).toBe(4)
  })

  it('returns null for an empty series', () => {
    expect(nearestIndexFromFraction(0.5, 0)).toBeNull()
  })
})

describe('axis tick selection', () => {
  it('selects a sparse set of evenly spaced indices', () => {
    expect(selectTickIndices(60, 5)).toEqual([0, 12, 24, 36, 48, 59])
  })

  it('never produces a dense comb when there are few points', () => {
    const small = selectTickIndices(4, 8)
    expect(small.length).toBeLessThanOrEqual(4)
    expect(small).toContain(0)
    expect(small).toContain(3)
  })

  it('returns just the sample index for a single point', () => {
    expect(selectTickIndices(1, 5)).toEqual([0])
  })

  it('targets a sane number of labels per period', () => {
    expect(targetTicksForHours(1)).toBe(5)
    expect(targetTicksForHours(6)).toBe(7)
    expect(targetTicksForHours(24)).toBe(8)
    expect(targetTicksForHours(168)).toBe(7)
  })
})

describe('load percentages', () => {
  it('converts a load average to a share of CPU capacity', () => {
    expect(loadPercent(4, 4)).toBe(100)
    expect(loadPercent(2, 4)).toBe(50)
    expect(loadPercent(8, 4)).toBe(200)
  })

  it('returns 0 when the CPU count is unknown', () => {
    expect(loadPercent(2, 0)).toBe(0)
  })

  it('formats the three load averages as percentages', () => {
    expect(formatLoadPercent([2, 4, 6], 4, 'en')).toBe('50% / 100% / 150%')
  })

  it('keeps the load domain at least 100% and grows with the peak', () => {
    expect(loadPercentDomain([sample({})])).toBe(100)
    expect(loadPercentDomain([sample({ load1: 6 })])).toBe(150)
  })
})