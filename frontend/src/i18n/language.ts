export type SupportedLanguage = 'ru' | 'en'

export const SUPPORTED_LANGUAGES: readonly SupportedLanguage[] = ['ru', 'en']

export const LOCALE_STORAGE_KEY = 'synchro.locale'

const DEFAULT_LANGUAGE: SupportedLanguage = 'ru'

const LANGUAGE_DIRECTION: Record<SupportedLanguage, 'ltr' | 'rtl'> = {
  ru: 'ltr',
  en: 'ltr',
}

export interface LocaleStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export interface DetectLanguageOptions {
  stored?: string | null
  navigatorLanguages?: readonly string[]
}

function getBrowserStorage(): LocaleStorage | null {
  if (typeof window === 'undefined') {
    return null
  }
  try {
    return window.localStorage
  } catch {
    return null
  }
}

export function normalizeLanguage(value: string | null | undefined): SupportedLanguage | null {
  if (!value) {
    return null
  }
  const base = value.trim().toLowerCase().split(/[-_]/)[0]
  return base === 'ru' || base === 'en' ? base : null
}

export function readStoredLanguage(storage: LocaleStorage | null = getBrowserStorage()): SupportedLanguage | null {
  if (!storage) {
    return null
  }
  try {
    return normalizeLanguage(storage.getItem(LOCALE_STORAGE_KEY))
  } catch {
    return null
  }
}

export function persistLanguage(
  language: SupportedLanguage,
  storage: LocaleStorage | null = getBrowserStorage(),
): void {
  if (!storage) {
    return
  }
  try {
    storage.setItem(LOCALE_STORAGE_KEY, language)
  } catch {
    // Private mode or a disabled storage must not break the language switch.
  }
}

export function readNavigatorLanguages(): readonly string[] {
  if (typeof navigator === 'undefined') {
    return []
  }
  if (Array.isArray(navigator.languages) && navigator.languages.length > 0) {
    return navigator.languages
  }
  return typeof navigator.language === 'string' ? [navigator.language] : []
}

export function detectLanguage(options: DetectLanguageOptions = {}): SupportedLanguage {
  const stored =
    options.stored !== undefined ? normalizeLanguage(options.stored) : readStoredLanguage()
  if (stored) {
    return stored
  }

  const candidates = options.navigatorLanguages ?? readNavigatorLanguages()
  for (const candidate of candidates) {
    const normalized = normalizeLanguage(candidate)
    if (normalized) {
      return normalized
    }
  }

  return DEFAULT_LANGUAGE
}

export function languageDirection(language: SupportedLanguage): 'ltr' | 'rtl' {
  return LANGUAGE_DIRECTION[language]
}

export function applyDocumentLanguage(language: SupportedLanguage): void {
  if (typeof document === 'undefined') {
    return
  }
  document.documentElement.lang = language
  document.documentElement.dir = languageDirection(language)
}
