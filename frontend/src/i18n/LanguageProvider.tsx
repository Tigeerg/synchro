import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import i18n, { getCurrentLanguage } from './index'
import {
  SUPPORTED_LANGUAGES,
  applyDocumentLanguage,
  normalizeLanguage,
  persistLanguage,
  type SupportedLanguage,
} from './language'

export interface LanguageContextValue {
  language: SupportedLanguage
  setLanguage: (language: SupportedLanguage) => void
  supportedLanguages: readonly SupportedLanguage[]
}

const LanguageContext = createContext<LanguageContextValue | null>(null)

export function LanguageProvider({ children }: { children: ReactNode }): JSX.Element {
  const [language, setLanguageState] = useState<SupportedLanguage>(() => getCurrentLanguage())

  useEffect(() => {
    applyDocumentLanguage(language)
  }, [language])

  useEffect(() => {
    function handleLanguageChanged(nextLanguage: string): void {
      const normalized = normalizeLanguage(nextLanguage)
      if (normalized) {
        setLanguageState(normalized)
        applyDocumentLanguage(normalized)
      }
    }

    i18n.on('languageChanged', handleLanguageChanged)
    return () => {
      i18n.off('languageChanged', handleLanguageChanged)
    }
  }, [])

  const setLanguage = useCallback((nextLanguage: SupportedLanguage): void => {
    const normalized = normalizeLanguage(nextLanguage)
    if (!normalized) {
      return
    }
    setLanguageState(normalized)
    persistLanguage(normalized)
    applyDocumentLanguage(normalized)
    void i18n.changeLanguage(normalized)
  }, [])

  const value = useMemo<LanguageContextValue>(
    () => ({
      language,
      setLanguage,
      supportedLanguages: SUPPORTED_LANGUAGES,
    }),
    [language, setLanguage],
  )

  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>
}

export function useLanguage(): LanguageContextValue {
  const context = useContext(LanguageContext)
  if (!context) {
    throw new Error('useLanguage must be used inside LanguageProvider')
  }
  return context
}
