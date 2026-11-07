/** Metric families with shared thresholds: CPU uses tighter bands than memory/disk. */
export type MetricKind = 'cpu' | 'memory' | 'disk'

/** Accessibility tone derived from a metric's usage value. */
export type MetricTone = 'ok' | 'warn' | 'danger' | 'neutral'

const WARNS: Record<MetricKind, number> = { cpu: 60, memory: 70, disk: 70 }
const DANGERS: Record<MetricKind, number> = { cpu: 85, memory: 90, disk: 90 }

/**
 * Classify a usage value:
 * - cpu:        <60 ok, 60–85 warn, >85 danger
 * - memory/disk:<70 ok, 70–90 warn, >90 danger
 * Non-finite values are neutral (data missing).
 */
export function metricTone(value: number, kind: MetricKind): MetricTone {
  if (!Number.isFinite(value)) {
    return 'neutral'
  }
  if (value > DANGERS[kind]) {
    return 'danger'
  }
  if (value >= WARNS[kind]) {
    return 'warn'
  }
  return 'ok'
}

/** Tailwind text color for a tone (readable on the dark surface). */
export function toneTextClass(tone: MetricTone): string {
  switch (tone) {
    case 'ok':
      return 'text-emerald-400'
    case 'warn':
      return 'text-amber-400'
    case 'danger':
      return 'text-red-400'
    default:
      return 'text-slate-400'
  }
}

/** Tailwind card border color for a tone. */
export function toneBorderClass(tone: MetricTone): string {
  switch (tone) {
    case 'ok':
      return 'border-emerald-500/40'
    case 'warn':
      return 'border-amber-500/40'
    case 'danger':
      return 'border-red-500/40'
    default:
      return 'border-white/[0.14]'
  }
}

/** i18n key for the human-readable tone label. */
export function toneLabelKey(tone: MetricTone): string {
  switch (tone) {
    case 'ok':
      return 'diagnostics.toneOk'
    case 'warn':
      return 'diagnostics.toneWarn'
    case 'danger':
      return 'diagnostics.toneDanger'
    default:
      return 'diagnostics.toneNeutral'
  }
}