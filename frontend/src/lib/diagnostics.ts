import i18n, { resolveLanguage } from '../i18n'
import type { SupportedLanguage } from '../i18n/language'
import type { DiagnosticsLogService, DiagnosticsSnapshot } from '../api/types'
import { formatNumber } from './format'

/** The owner-only diagnostics screen and its menu entry mirror the analytics gate. */
export function canSeeOwnerDiagnostics(user: { is_owner?: boolean } | null): boolean {
  return user?.is_owner === true
}

/** Services offered by the log tabs, in display order. */
export const LOG_SERVICES: readonly DiagnosticsLogService[] = ['backend', 'web', 'caddy']

/** A snapshot older than this is treated as stale even if the flag is missing. */
export const DIAGNOSTICS_STALE_MS = 2 * 60 * 1000

/** True when the snapshot is flagged stale or its collected_at is too old/unknown. */
export function isDiagnosticsStale(
  snapshot: Pick<DiagnosticsSnapshot, 'stale' | 'collected_at'>,
  now: number,
): boolean {
  if (snapshot.stale) {
    return true
  }
  const collected = Date.parse(snapshot.collected_at)
  if (Number.isNaN(collected)) {
    return true
  }
  return now - collected > DIAGNOSTICS_STALE_MS
}

/** Coerces an arbitrary string to a known log service, or null when invalid. */
export function validLogService(value: string | null | undefined): DiagnosticsLogService | null {
  if (!value) {
    return null
  }
  return (LOG_SERVICES as readonly string[]).includes(value)
    ? (value as DiagnosticsLogService)
    : null
}

const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'] as const

function intlLocale(language: SupportedLanguage): string {
  return language === 'ru' ? 'ru-RU' : 'en-US'
}

/** Human-readable decimal byte size, e.g. "1.5 GB" (locale-aware number). */
export function formatBytes(value: number, locale?: string): string {
  if (!Number.isFinite(value) || value <= 0) {
    return `0 ${BYTE_UNITS[0]}`
  }
  const language = resolveLanguage(locale)
  const exponent = Math.min(Math.floor(Math.log(value) / Math.log(1000)), BYTE_UNITS.length - 1)
  const amount = value / 1000 ** exponent
  const formatted = new Intl.NumberFormat(intlLocale(language), {
    maximumFractionDigits: amount >= 100 ? 0 : 1,
  }).format(amount)
  return `${formatted} ${BYTE_UNITS[exponent]}`
}

/** Percentage of used against total, capped at 100; 0% when total is unknown. */
export function formatPercent(used: number, total: number): string {
  if (!(total > 0)) {
    return '0%'
  }
  const safeUsed = Number.isFinite(used) && used > 0 ? used : 0
  const percent = Math.round((safeUsed / total) * 100)
  return `${Math.min(100, percent)}%`
}

/** Compact uptime, e.g. "1d 2h 30m", "45m", "0m". */
export function formatUptime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return '0m'
  }
  const totalSeconds = Math.floor(seconds)
  const days = Math.floor(totalSeconds / 86400)
  const hours = Math.floor((totalSeconds % 86400) / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const parts: string[] = []
  if (days > 0) {
    parts.push(`${days}d`)
  }
  if (hours > 0) {
    parts.push(`${hours}h`)
  }
  if (minutes > 0 || parts.length === 0) {
    parts.push(`${minutes}m`)
  }
  return parts.join(' ')
}

/** The three load averages joined as "0.5 / 0.7 / 0.9". */
export function formatLoadAverage(load: readonly [number, number, number], locale?: string): string {
  return load.map((value) => formatNumber(value, locale)).join(' / ')
}

/** Whole seconds between a snapshot's collected_at and now (never negative). */
export function updatedAgeSeconds(collectedAt: string, now: number): number {
  const date = Date.parse(collectedAt)
  if (Number.isNaN(date)) {
    return 0
  }
  return Math.max(0, Math.floor((now - date) / 1000))
}

/** Localized "Updated N seconds ago" for the given age in seconds. */
export function formatUpdatedAgo(seconds: number, locale?: string): string {
  const safe = Math.max(0, Math.floor(seconds))
  const language = resolveLanguage(locale)
  return i18n.t('diagnostics.updatedAgo', {
    count: safe,
    formattedCount: formatNumber(safe, language),
    lng: language,
  })
}

/** Load-card explanation using the host's logical CPU count. */
export function loadHintText(cpu: number, locale?: string): string {
  const language = resolveLanguage(locale)
  return i18n.t('diagnostics.loadHint', {
    cpu: formatNumber(cpu, language),
    lng: language,
  })
}