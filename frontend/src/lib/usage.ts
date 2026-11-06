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