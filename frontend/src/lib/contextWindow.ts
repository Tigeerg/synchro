/**
 * Pure helpers for the chat-header context-fill indicator (Step 2.6.8).
 * Kept free of React/i18n so they are trivially unit-testable.
 */

/** Green < 60%, amber 60–85%, red > 85%. */
export type ContextTone = 'ok' | 'warn' | 'danger'

export const LOW_FILL_PERCENT = 60
export const HIGH_FILL_PERCENT = 85

const TOKEN_COMPACT = new Intl.NumberFormat('en', {
  notation: 'compact',
  maximumFractionDigits: 1,
})

const PERCENT_FORMAT = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })

/**
 * Compact token count, e.g. 1200 → "1.2K", 128000 → "128K", 1000000 → "1M".
 * Follows the frozen contract's `12K / 128K` style (English compact notation
 * regardless of the active language, so the figure stays stable and short).
 */
export function formatTokens(value: number): string {
  const tokens = Number.isFinite(value) && value > 0 ? value : 0
  return TOKEN_COMPACT.format(tokens)
}

/** A fill percentage clamped to 0..100 with at most one decimal (e.g. "9.4"). */
export function formatFillPercent(value: number): string {
  const normal = Number.isFinite(value) ? value : 0
  const clamped = Math.max(0, Math.min(100, normal))
  return PERCENT_FORMAT.format(Math.round(clamped * 10) / 10)
}

/** `used / limit * 100` clamped to 0..100. A non-positive limit yields 0. */
export function contextPercent(used: number, limit: number): number {
  if (!Number.isFinite(limit) || limit <= 0) {
    return 0
  }
  const usedTokens = Number.isFinite(used) && used > 0 ? used : 0
  return Math.max(0, Math.min(100, (usedTokens / limit) * 100))
}

/** Map a fill percentage to the design-system tone (green / amber / red). */
export function contextTone(percent: number): ContextTone {
  if (percent < LOW_FILL_PERCENT) {
    return 'ok'
  }
  if (percent <= HIGH_FILL_PERCENT) {
    return 'warn'
  }
  return 'danger'
}
