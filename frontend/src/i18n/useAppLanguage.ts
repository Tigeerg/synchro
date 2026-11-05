import { useCallback } from 'react'
import { useAuth } from '../auth/AuthContext'
import { useLanguage } from './LanguageProvider'
import type { SupportedLanguage } from './language'

/**
 * Language switch that also persists the choice in the owner profile.
 *
 * Anonymous users keep the local preference until they sign in. Authenticated users
 * get the same language on every device.
 */
export function useAppLanguage() {
  const { language, setLanguage: setLocalLanguage, supportedLanguages } = useLanguage()
  const { status, updateLocale } = useAuth()

  const setLanguage = useCallback(
    (next: SupportedLanguage): void => {
      setLocalLanguage(next)
      if (status === 'authenticated') {
        void updateLocale(next).catch((error: unknown) => {
          // Keep the local choice; the profile will catch up on the next change.
          console.warn('Could not save the language preference in the profile.', error)
        })
      }
    },
    [setLocalLanguage, status, updateLocale],
  )

  return { language, setLanguage, supportedLanguages }
}
