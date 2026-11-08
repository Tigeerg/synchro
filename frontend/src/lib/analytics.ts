import { resolveLanguage } from '../i18n'
import type { SupportedLanguage } from '../i18n/language'
import type { AnalyticsUser } from '../api/types'

const INTL_LOCALES: Record<SupportedLanguage, string> = {
  ru: 'ru-RU',
  en: 'en-US',
}

/** The analytics screen and its menu entry are owner-only features. */
export function canSeeOwnerAnalytics(user: { is_owner?: boolean } | null): boolean {
  return user?.is_owner === true
}

export function sumTokens(input: number, output: number): number {
  const safeInput = Number.isFinite(input) ? input : 0
  const safeOutput = Number.isFinite(output) ? output : 0
  return safeInput + safeOutput
}

/** 0..1 height for a bar relative to the largest value in the set. */
export function barRatio(value: number, max: number): number {
  if (!(max > 0)) {
    return 0
  }
  const raw = value / max
  return raw < 0 ? 0 : raw > 1 ? 1 : raw
}

/** Descending by cost, then ascending by name — the contract sort for analytics rows. */
export function sortByCostDesc<T>(
  items: readonly T[],
  getCost: (item: T) => number,
  getName: (item: T) => string,
): T[] {
  return [...items].sort((a, b) => {
    const costA = Number.isFinite(getCost(a)) ? getCost(a) : 0
    const costB = Number.isFinite(getCost(b)) ? getCost(b) : 0
    if (costB !== costA) {
      return costB - costA
    }
    return getName(a).localeCompare(getName(b))
  })
}

/** Compact token count, e.g. "1.5K" or "2.3M". */
export function formatTokens(value: number, locale?: string): string {
  const language = resolveLanguage(locale)
  const amount = Number.isFinite(value) && value > 0 ? value : 0
  return new Intl.NumberFormat(INTL_LOCALES[language], {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(amount)
}

/**
 * Display name for a user row: falls back to email so an empty display name
 * never renders as a blank cell.
 */
export function userName(email: string, displayName: string): string {
  const name = displayName?.trim()
  return name ? name : email
}

/**
 * Clients ordered by AI spend (cost, then tokens, then name) — the sort used
 * for the diagnostics "clients" table.
 */
export function sortClientsByCost(items: readonly AnalyticsUser[]): AnalyticsUser[] {
  return [...items].sort((a, b) => {
    const costA = Number.isFinite(a.cost_rub) ? a.cost_rub : 0
    const costB = Number.isFinite(b.cost_rub) ? b.cost_rub : 0
    if (costB !== costA) {
      return costB - costA
    }
    const tokensA = sumTokens(a.input_tokens, a.output_tokens)
    const tokensB = sumTokens(b.input_tokens, b.output_tokens)
    if (tokensB !== tokensA) {
      return tokensB - tokensA
    }
    return userName(a.email, a.display_name).localeCompare(userName(b.email, b.display_name))
  })
}

/** Nearest whole-day analytics window for a diagnostics period in hours. */
export function nearestAnalyticsDays(hours: number): number {
  return hours >= 168 ? 7 : 1
}

/** Top consumers by spend, limited to the given count (default 5). */
export function topClients(items: readonly AnalyticsUser[], limit = 5): AnalyticsUser[] {
  return sortClientsByCost(items).slice(0, limit)
}

export type QuotaLevel = 'ok' | 'near' | 'exceeded'

/**
 * How close usage is to a monthly quota limit, as a ratio (0 = none,
 * 1 = limit reached, >1 = exceeded). No limit (null/undefined/<=0) is `null`.
 */
export function quotaRatio(used: number, limit: number | null | undefined): number | null {
  const safeUsed = Number.isFinite(used) ? Math.max(used, 0) : 0
  if (limit == null || !(limit > 0)) {
    return null
  }
  return safeUsed / limit
}

/**
 * Status of usage against a monthly limit: exceeded at >=1, near at >=0.8,
 * otherwise ok. Returns null when there is no limit.
 */
export function quotaLevel(used: number, limit: number | null | undefined): QuotaLevel | null {
  const ratio = quotaRatio(used, limit)
  if (ratio === null) {
    return null
  }
  if (ratio >= 1) {
    return 'exceeded'
  }
  if (ratio >= 0.8) {
    return 'near'
  }
  return 'ok'
}