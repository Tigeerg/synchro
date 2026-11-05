import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { applyDocumentLanguage, detectLanguage, normalizeLanguage, type SupportedLanguage } from './language'
import { en } from './locales/en'
import { ru } from './locales/ru'

export const DEFAULT_NAMESPACE = 'translation'

export const initialLanguage: SupportedLanguage = detectLanguage()

void i18n.use(initReactI18next).init({
  resources: {
    ru: { translation: ru },
    en: { translation: en },
  },
  lng: initialLanguage,
  fallbackLng: 'ru',
  supportedLngs: ['ru', 'en'],
  nonExplicitSupportedLngs: true,
  defaultNS: DEFAULT_NAMESPACE,
  ns: [DEFAULT_NAMESPACE],
  interpolation: {
    // React escapes rendered values; double escaping would show entities in the UI.
    escapeValue: false,
  },
  returnNull: false,
  initAsync: false,
})

applyDocumentLanguage(initialLanguage)

export function getCurrentLanguage(): SupportedLanguage {
  return normalizeLanguage(i18n.resolvedLanguage ?? i18n.language) ?? detectLanguage()
}

export function resolveLanguage(locale?: string | null): SupportedLanguage {
  return normalizeLanguage(locale) ?? getCurrentLanguage()
}

export function translate(key: string, options?: Record<string, unknown>): string {
  return i18n.t(key, options)
}

export default i18n
