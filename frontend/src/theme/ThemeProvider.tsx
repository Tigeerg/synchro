import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { useAuth } from '../auth/AuthContext'
import {
  applyTheme,
  readTheme,
  writeTheme,
  type ThemeSetting,
} from '../lib/theme'

interface ThemeContextValue {
  theme: ThemeSetting
  setTheme: (setting: ThemeSetting) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

function userIdFromUser(user: { id: string } | null): string | null {
  return user?.id ?? null
}

/**
 * Applies the per-user theme to `document.documentElement` and keeps the
 * setting in sync with the OS preference while it is `system`. Re-applies when
 * the signed-in user changes so each account keeps its own choice.
 */
export function ThemeProvider({ children }: { children: ReactNode }): JSX.Element {
  const { user } = useAuth()
  const userId = userIdFromUser(user)
  const [theme, setThemeState] = useState<ThemeSetting>(() => readTheme(userId))

  // Apply as soon as we have a user id (login/logout changes the storage scope).
  useEffect(() => {
    const stored = readTheme(userId)
    setThemeState(stored)
    applyTheme(stored)
  }, [userId])

  // Keep a `system` theme in sync with the OS while the tab is open.
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return undefined
    }
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    const handler = (): void => {
      applyTheme(theme)
    }
    query.addEventListener('change', handler)
    return () => query.removeEventListener('change', handler)
  }, [theme])

  const setTheme = useCallback(
    (setting: ThemeSetting): void => {
      writeTheme(userId, setting)
      setThemeState(setting)
      applyTheme(setting)
    },
    [userId],
  )

  const value = useMemo<ThemeContextValue>(
    () => ({ theme, setTheme }),
    [theme, setTheme],
  )

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext)
  if (!context) {
    throw new Error('useTheme must be used inside ThemeProvider')
  }
  return context
}