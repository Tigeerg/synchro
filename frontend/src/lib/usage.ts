import i18n, { resolveLanguage } from '../i18n'
import type { ConversationUsage } from '../api/types'
import type { SupportedLanguage } from '../i18n/language'
import { formatRub } from './format'

const INTL_LOCALES: Record<SupportedLanguage, string> = {
  ru: 'ru-RU',
  en: 'en-US',
}

function compactTokens(value: number, language: SupportedLanguage): string {
  const amount = Number.isFinite(value) && value > 0 ? value : 0
  return new Intl.NumberFormat(INTL_LOCALES[language], {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(amount)
}

/**
 * Compact one-line usage label for the chat header, e.g. "1.2K tok. - 3.45 RUB".
 * Words and separators come from the active translation catalog.
 */
export function usageCompactLabel(usage: ConversationUsage, locale?: string): string {
  const language = resolveLanguage(locale)
  const tokens = compactTokens(usage.input_tokens + usage.output_tokens, language)
  const cost = formatRub(usage.cost_rub, language)
  return i18n.t('chat.usageCompact', { tokens, cost, lng: language })
}

/**
 * Verbose breakdown used as the tooltip / aria description of the compact label,
 * e.g. "1.2K in / 300 out - 3.45 RUB".
 */
export function usageDetailLabel(usage: ConversationUsage, locale?: string): string {
  const language = resolveLanguage(locale)
  const input = compactTokens(usage.input_tokens, language)
  const output = compactTokens(usage.output_tokens, language)
  const cost = formatRub(usage.cost_rub, language)
  return i18n.t('chat.usageDetail', { input, output, cost, lng: language })
}

/** Number of generated images, defaulting to 0 when absent or negative. */
function imageCount(usage: ConversationUsage): number {
  const value = usage.image_count ?? 0
  return Number.isFinite(value) && value > 0 ? Math.round(value) : 0
}

/**
 * Compact image-usage label for the chat header, e.g. "3 · 2,7 ₽".
 * Returns null when there is no image generation to show.
 */
export function imageUsageCompactLabel(
  usage: ConversationUsage,
  locale?: string,
): string | null {
  const count = imageCount(usage)
  if (count <= 0) {
    return null
  }
  const language = resolveLanguage(locale)
  const cost = formatRub(usage.image_cost_rub ?? 0, language)
  return i18n.t('chat.imageUsageCompact', { count, cost, lng: language })
}

/**
 * Verbose image-usage label used as the tooltip / aria description,
 * e.g. "Image generation: 3 · 2,7 ₽". Returns null when no images.
 */
export function imageUsageDetailLabel(
  usage: ConversationUsage,
  locale?: string,
): string | null {
  const count = imageCount(usage)
  if (count <= 0) {
    return null
  }
  const language = resolveLanguage(locale)
  const cost = formatRub(usage.image_cost_rub ?? 0, language)
  return i18n.t('chat.imageUsageDetail', { count, cost, lng: language })
}