import { resolveLanguage } from '../i18n'
import type { SupportedLanguage } from '../i18n/language'
import type {
  DiagnosticsContainer,
  DiagnosticsPeaks,
  DiagnosticsSample,
} from '../api/types'
import { formatNumber } from './format'

export type ChartDomain = 'percent' | 'load'

/** History period sizes offered by the period switch, mapped by hours. */
export const HISTORY_HOURS = [1, 6, 24, 168] as const
export type HistoryPeriodHours = (typeof HISTORY_HOURS)[number]

const PERIOD_LABEL_KEYS: Record<number, string> = {
  1: 'diagHist.period1h',
  6: 'diagHist.period6h',
  24: 'diagHist.period24h',
  168: 'diagHist.period7d',
}

/** Number of rendered points requested per period (clamped by the API at 1000). */
export function pointsForHours(hours: number): number {
  if (hours <= 1) return 60
  if (hours <= 6) return 360
  if (hours <= 24) return 720
  return 1000
}

/** i18n key for a period's switch label. */
export function periodLabelKey(hours: number): string {
  return PERIOD_LABEL_KEYS[hours] ?? 'diagHist.period24h'
}

/** Peak values computed from raw samples (fallback to the server-provided ones). */
export function computePeaks(samples: readonly DiagnosticsSample[]): DiagnosticsPeaks {
  let cpu = 0
  let load1 = 0
  let load5 = 0
  let load15 = 0
  let memory = 0
  let disk = 0
  let containerCpu = 0
  for (const sample of samples) {
    cpu = Math.max(cpu, sample.cpu_percent)
    load1 = Math.max(load1, sample.load1)
    load5 = Math.max(load5, sample.load5)
    load15 = Math.max(load15, sample.load15)
    memory = Math.max(memory, sample.memory_percent)
    disk = Math.max(disk, sample.disk_percent)
    containerCpu = Math.max(containerCpu, sample.container_cpu_max)
  }
  return {
    cpu_percent: cpu,
    load1,
    load5,
    load15,
    memory_percent: memory,
    disk_percent: disk,
    container_cpu_max: containerCpu,
  }
}

/** Clamped 0..100 usage share, or 0 when total is unknown. */
export function percentValue(used: number, total: number): number {
  if (!(total > 0)) {
    return 0
  }
  const safeUsed = Number.isFinite(used) && used > 0 ? used : 0
  return Math.min(100, Math.round((safeUsed / total) * 100))
}

/** Highest container CPU across the snapshot, 0 when empty. */
export function maxContainerCpu(containers: readonly DiagnosticsContainer[]): number {
  let max = 0
  for (const container of containers) {
    if (Number.isFinite(container.cpu_percent)) {
      max = Math.max(max, container.cpu_percent)
    }
  }
  return max
}

/** Chord height for a given sample value, in view-box units (0 = min, top). */
export function chartY(value: number, maxVal: number, height: number): number {
  if (!(maxVal > 0)) {
    return height
  }
  const raw = Math.min(1, Math.max(0, value / maxVal))
  return height * (1 - raw)
}

/** X coordinate for the i-th of n samples across a width (0 = left). */
export function chartX(index: number, count: number, width: number): number {
  if (count <= 1) {
    return width / 2
  }
  return (index / (count - 1)) * width
}

/** Nearest sample index for a horizontal fraction (0..1) across n samples. */
export function nearestIndexFromFraction(fraction: number, count: number): number | null {
  if (count <= 0) {
    return null
  }
  const clamped = Math.min(1, Math.max(0, fraction))
  return Math.round(clamped * (count - 1))
}

/**
 * SVG polyline string for a value series. Values are normalized to the used
 * domain and mapped onto the view-box so the chart scales responsively.
 */
export function buildPolyline(
  samples: readonly DiagnosticsSample[],
  getValue: (s: DiagnosticsSample) => number,
  width: number,
  height: number,
  maxVal: number,
): string {
  if (samples.length === 0) {
    return ''
  }
  const safeMax = maxVal > 0 ? maxVal : 1
  return samples
    .map((sample, index) => {
      const x = chartX(index, samples.length, width)
      const y = chartY(getValue(sample), safeMax, height)
      return `${x.toFixed(2)},${y.toFixed(2)}`
    })
    .join(' ')
}

/** Vertical axis maximum used to scale the chart. */
export function resolveDomain(
  lines: readonly { getValue: (s: DiagnosticsSample) => number }[],
  samples: readonly DiagnosticsSample[],
  domain: ChartDomain,
): number {
  if (domain === 'percent') {
    return 100
  }
  let max = 0
  for (const line of lines) {
    for (const sample of samples) {
      max = Math.max(max, line.getValue(sample))
    }
  }
  return Math.max(1, max)
}

/** Compact axis/peak label: "80%" for percent, a plain number for load. */
export function formatValueLabel(value: number, domain: ChartDomain, locale?: string): string {
  const language = resolveLanguage(locale)
  const safe = Number.isFinite(value) ? value : 0
  if (domain === 'percent') {
    return `${formatNumber(Math.round(safe), language)}%`
  }
  return formatNumber(safe, language)
}

/** Compact CPU usage label that keeps a fractional part, e.g. "42.3%". */
export function formatCpuPercent(value: number, locale?: string): string {
  const language = resolveLanguage(locale)
  const safe = Number.isFinite(value) ? value : 0
  return `${formatNumber(safe, language)}%`
}

function intlLocale(language: SupportedLanguage): string {
  return language === 'ru' ? 'ru-RU' : 'en-US'
}

/** Short time label for the x-axis: time-of-day for short periods, date for 7 days. */
export function formatChartAxisTime(value: string, hours: number, locale?: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  const language = resolveLanguage(locale)
  if (hours >= 168) {
    return new Intl.DateTimeFormat(intlLocale(language), {
      day: '2-digit',
      month: '2-digit',
    }).format(date)
  }
  return new Intl.DateTimeFormat(intlLocale(language), {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

/** Tooltip time for a hovered point: clock time, or a fuller date for 7 days. */
export function formatTooltipTime(value: string, hours: number, locale?: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  const language = resolveLanguage(locale)
  if (hours >= 168) {
    return new Intl.DateTimeFormat(intlLocale(language), {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    }).format(date)
  }
  return new Intl.DateTimeFormat(intlLocale(language), {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

/** Target number of x-axis tick labels per period (kept sparse, not a comb). */
export function targetTicksForHours(hours: number): number {
  if (hours <= 1) return 5
  if (hours <= 6) return 7
  if (hours <= 24) return 8
  return 7
}

/**
 * Evenly selected sample indices to label on the x-axis. Scales down when the
 * history has very few points so labels never crowd the chart.
 */
export function selectTickIndices(count: number, targetTicks: number): number[] {
  if (count <= 0) {
    return []
  }
  if (count === 1) {
    return [0]
  }
  const step = Math.max(1, Math.ceil(count / targetTicks))
  const indices: number[] = []
  for (let i = 0; i < count; i += step) {
    indices.push(i)
  }
  if (indices[indices.length - 1] !== count - 1 && (count - 1) % step !== 0) {
    indices.push(count - 1)
  }
  return indices
}

/** Load as a percentage of CPU capacity: load / cpu_count * 100. */
export function loadPercent(load: number, cpuCount: number): number {
  if (!(cpuCount > 0)) {
    return 0
  }
  const safeLoad = Number.isFinite(load) ? load : 0
  return (safeLoad / cpuCount) * 100
}

/** All three load averages rendered as percentages joined by " / ". */
export function formatLoadPercent(
  load: readonly [number, number, number],
  cpuCount: number,
  locale?: string,
): string {
  const language = resolveLanguage(locale)
  return load.map((value) => formatValueLabel(loadPercent(value, cpuCount), 'percent', language)).join(' / ')
}

/**
 * Vertical domain for the load chart in percent: at least 100 so the capacity
 * line is meaningful, growing to the peak when the load averages exceed 100%.
 */
export function loadPercentDomain(samples: readonly DiagnosticsSample[]): number {
  let peak = 0
  for (const sample of samples) {
    peak = Math.max(
      peak,
      loadPercent(sample.load1, sample.cpu_count),
      loadPercent(sample.load5, sample.cpu_count),
      loadPercent(sample.load15, sample.cpu_count),
    )
  }
  return Math.max(100, peak)
}