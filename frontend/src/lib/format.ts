import i18n, { resolveLanguage } from '../i18n'
import type { SupportedLanguage } from '../i18n/language'

const INTL_LOCALES: Record<SupportedLanguage, string> = {
  ru: 'ru-RU',
  en: 'en-US',
}

const numberFormatters = new Map<SupportedLanguage, Intl.NumberFormat>()
const timeFormatters = new Map<SupportedLanguage, Intl.DateTimeFormat>()
const dayMonthFormatters = new Map<SupportedLanguage, Intl.DateTimeFormat>()
const fullDateFormatters = new Map<SupportedLanguage, Intl.DateTimeFormat>()
const dateTimeFormatters = new Map<SupportedLanguage, Intl.DateTimeFormat>()

function intlLocale(language: SupportedLanguage): string {
  return INTL_LOCALES[language]
}

function getNumberFormatter(language: SupportedLanguage): Intl.NumberFormat {
  const cached = numberFormatters.get(language)
  if (cached) {
    return cached
  }
  const formatter = new Intl.NumberFormat(intlLocale(language))
  numberFormatters.set(language, formatter)
  return formatter
}

function getTimeFormatter(language: SupportedLanguage): Intl.DateTimeFormat {
  const cached = timeFormatters.get(language)
  if (cached) {
    return cached
  }
  const formatter = new Intl.DateTimeFormat(intlLocale(language), {
    hour: '2-digit',
    minute: '2-digit',
  })
  timeFormatters.set(language, formatter)
  return formatter
}

function getDayMonthFormatter(language: SupportedLanguage): Intl.DateTimeFormat {
  const cached = dayMonthFormatters.get(language)
  if (cached) {
    return cached
  }
  const formatter = new Intl.DateTimeFormat(intlLocale(language), {
    day: 'numeric',
    month: 'short',
  })
  dayMonthFormatters.set(language, formatter)
  return formatter
}

function getFullDateFormatter(language: SupportedLanguage): Intl.DateTimeFormat {
  const cached = fullDateFormatters.get(language)
  if (cached) {
    return cached
  }
  const formatter = new Intl.DateTimeFormat(intlLocale(language), {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  })
  fullDateFormatters.set(language, formatter)
  return formatter
}

function getDateTimeFormatter(language: SupportedLanguage): Intl.DateTimeFormat {
  const cached = dateTimeFormatters.get(language)
  if (cached) {
    return cached
  }
  const formatter = new Intl.DateTimeFormat(intlLocale(language), {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
  dateTimeFormatters.set(language, formatter)
  return formatter
}

export function formatNumber(value: number, locale?: string): string {
  if (!Number.isFinite(value)) {
    return '0'
  }
  return getNumberFormatter(resolveLanguage(locale)).format(value)
}

export function formatRub(value: number | string, locale?: string): string {
  const numeric = typeof value === 'number' ? value : Number(value)
  const language = resolveLanguage(locale)
  const amount = Number.isFinite(numeric) && numeric > 0 ? numeric : 0
  const maximumFractionDigits = amount > 0 && amount < 0.01 ? 4 : 2
  return new Intl.NumberFormat(intlLocale(language), {
    style: 'currency',
    currency: 'RUB',
    minimumFractionDigits: 0,
    maximumFractionDigits,
  }).format(amount)
}

export function formatTime(value: string, locale?: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return getTimeFormatter(resolveLanguage(locale)).format(date)
}

export function formatDateTime(value: string, locale?: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return getDateTimeFormatter(resolveLanguage(locale)).format(date)
}

export function formatRelativeDate(value: string, locale?: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }

  const language = resolveLanguage(locale)
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const startOfDate = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  const dayDifference = Math.round(
    (startOfToday.getTime() - startOfDate.getTime()) / (24 * 60 * 60 * 1000),
  )

  if (dayDifference === 0) {
    return getTimeFormatter(language).format(date)
  }
  if (dayDifference === 1) {
    return i18n.t('common.yesterday', { lng: language })
  }
  if (date.getFullYear() === now.getFullYear()) {
    return getDayMonthFormatter(language).format(date)
  }
  return getFullDateFormatter(language).format(date)
}

export function pluralRu(count: number, forms: [string, string, string]): string {
  const absolute = Math.abs(count) % 100
  const lastDigit = absolute % 10
  if (absolute > 10 && absolute < 20) {
    return forms[2]
  }
  if (lastDigit === 1) {
    return forms[0]
  }
  if (lastDigit >= 2 && lastDigit <= 4) {
    return forms[1]
  }
  return forms[2]
}

export function messagesLabel(count: number, locale?: string): string {
  const language = resolveLanguage(locale)
  return i18n.t('common.messagesCount', {
    count,
    formattedCount: getNumberFormatter(language).format(count),
    lng: language,
  })
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) {
    return 'S'
  }
  return parts
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')
}
