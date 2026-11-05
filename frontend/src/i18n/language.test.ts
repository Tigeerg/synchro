import { describe, expect, it } from 'vitest'
import {
  LOCALE_STORAGE_KEY,
  detectLanguage,
  normalizeLanguage,
  persistLanguage,
  readStoredLanguage,
  type LocaleStorage,
} from './language'

function createStorage(initial: Record<string, string> = {}): LocaleStorage & {
  values: Record<string, string>
} {
  const values: Record<string, string> = { ...initial }
  return {
    values,
    getItem(key: string): string | null {
      return values[key] ?? null
    },
    setItem(key: string, value: string): void {
      values[key] = value
    },
  }
}

describe('normalizeLanguage', () => {
  it('accepts supported language tags with regions', () => {
    expect(normalizeLanguage('ru')).toBe('ru')
    expect(normalizeLanguage('ru-RU')).toBe('ru')
    expect(normalizeLanguage('en-US')).toBe('en')
    expect(normalizeLanguage('EN')).toBe('en')
  })

  it('rejects unsupported or empty values', () => {
    expect(normalizeLanguage('de-DE')).toBeNull()
    expect(normalizeLanguage('')).toBeNull()
    expect(normalizeLanguage(null)).toBeNull()
  })
})

describe('detectLanguage', () => {
  it('prefers a stored supported language over the browser languages', () => {
    expect(detectLanguage({ stored: 'en', navigatorLanguages: ['ru-RU'] })).toBe('en')
  })

  it('ignores an unsupported stored value and falls back to the browser', () => {
    expect(detectLanguage({ stored: 'de', navigatorLanguages: ['ru-RU', 'en-US'] })).toBe('ru')
  })

  it('picks the first supported browser language', () => {
    expect(detectLanguage({ stored: null, navigatorLanguages: ['de-DE', 'en-GB'] })).toBe('en')
  })

  it('falls back to Russian when nothing is supported', () => {
    expect(detectLanguage({ stored: null, navigatorLanguages: ['fr-FR', 'de-DE'] })).toBe('ru')
    expect(detectLanguage({ stored: null, navigatorLanguages: [] })).toBe('ru')
  })
})

describe('language persistence', () => {
  it('reads a stored supported language', () => {
    const storage = createStorage({ [LOCALE_STORAGE_KEY]: 'en' })
    expect(readStoredLanguage(storage)).toBe('en')
  })

  it('ignores unsupported stored values', () => {
    const storage = createStorage({ [LOCALE_STORAGE_KEY]: 'de' })
    expect(readStoredLanguage(storage)).toBeNull()
  })

  it('persists the selected language under the stable key', () => {
    const storage = createStorage()
    persistLanguage('en', storage)
    expect(storage.values[LOCALE_STORAGE_KEY]).toBe('en')
  })
})
