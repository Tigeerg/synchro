import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { useNavigate } from 'react-router-dom'
import { AUTH_EXPIRED_EVENT, refreshSession } from '../api/client'
import { authApi } from '../api/endpoints'
import { normalizeError } from '../api/errors'
import type { RegisterRequest, User } from '../api/types'
import type { ModelPreferences } from '../api/types'
import { useLanguage } from '../i18n/LanguageProvider'
import type { SupportedLanguage } from '../i18n/language'
import { clearTokens, hasStoredTokens, readAccessToken, readRefreshToken, writeTokens } from './tokens'

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated'

interface AuthContextValue {
  user: User | null
  status: AuthStatus
  login: (email: string, password: string) => Promise<void>
  register: (payload: RegisterRequest) => Promise<void>
  adoptTokens: (access: string, refresh: string) => Promise<void>
  updateLocale: (locale: SupportedLanguage) => Promise<void>
  updateProfile: (patch: {
    default_provider_profile_id?: string | null
    default_image_model?: string | null
    model_preferences?: ModelPreferences
  }) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }): JSX.Element {
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState<AuthStatus>('loading')
  const { language, setLanguage } = useLanguage()
  const navigate = useNavigate()

  useEffect(() => {
    let cancelled = false

    async function bootstrap(): Promise<void> {
      if (!hasStoredTokens()) {
        if (!cancelled) {
          setStatus('anonymous')
        }
        return
      }

      try {
        if (!readAccessToken() && readRefreshToken()) {
          const refreshed = await refreshSession()
          if (!refreshed) {
            throw new Error('session refresh failed')
          }
        }
        const currentUser = await authApi.me()
        if (!cancelled) {
          setUser(currentUser)
          setLanguage(currentUser.locale)
          setStatus('authenticated')
        }
      } catch (error) {
        const normalized = normalizeError(error)
        if (normalized.status === 401 || normalized.status === 403) {
          clearTokens()
        }
        if (!cancelled) {
          setUser(null)
          setStatus('anonymous')
        }
      }
    }

    void bootstrap()
    return () => {
      cancelled = true
    }
  }, [setLanguage])

  useEffect(() => {
    function handleExpired(): void {
      setUser(null)
      setStatus('anonymous')
      navigate('/login?expired=1', { replace: true })
    }

    window.addEventListener(AUTH_EXPIRED_EVENT, handleExpired)
    return () => {
      window.removeEventListener(AUTH_EXPIRED_EVENT, handleExpired)
    }
  }, [navigate])

  const login = useCallback(
    async (email: string, password: string): Promise<void> => {
      const response = await authApi.login({ email: email.trim(), password })
      writeTokens(response.tokens)
      setUser(response.user)
      setLanguage(response.user.locale)
      setStatus('authenticated')
    },
    [setLanguage],
  )

  const register = useCallback(
    async (payload: RegisterRequest): Promise<void> => {
      const response = await authApi.register({
        ...payload,
        email: payload.email.trim(),
        display_name: payload.display_name?.trim() || undefined,
        locale: payload.locale ?? language,
      })
      writeTokens(response.tokens)
      setUser(response.user)
      setLanguage(response.user.locale)
      setStatus('authenticated')
    },
    [language, setLanguage],
  )

  const updateLocale = useCallback(
    async (locale: SupportedLanguage): Promise<void> => {
      const updated = await authApi.updatePreferences({ locale })
      setUser(updated)
      setLanguage(updated.locale)
    },
    [setLanguage],
  )

  /** Persist profile fields (e.g. the default provider) and refresh the cached user. */
  const updateProfile = useCallback(
    async (patch: {
      default_provider_profile_id?: string | null
      default_image_model?: string | null
      model_preferences?: ModelPreferences
    }): Promise<void> => {
      const updated = await authApi.updateProfile(patch)
      setUser(updated)
    },
    [],
  )

  /**
   * Adopt an already-issued token pair (from the OAuth redirect), persist it,
   * then load the profile. Uses the same session path as a normal login.
   */
  const adoptTokens = useCallback(
    async (access: string, refresh: string): Promise<void> => {
      writeTokens({
        access_token: access,
        refresh_token: refresh,
        token_type: 'bearer',
        expires_in: 0,
      })
      const currentUser = await authApi.me()
      setUser(currentUser)
      setLanguage(currentUser.locale)
      setStatus('authenticated')
    },
    [setLanguage],
  )

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authApi.logout()
    } catch (error) {
      const normalized = normalizeError(error)
      if (normalized.code !== 'aborted') {
        console.info('Logout request failed, clearing the local session anyway.', normalized.message)
      }
    } finally {
      clearTokens()
      setUser(null)
      setStatus('anonymous')
    }
  }, [])

  const value = useMemo<AuthContextValue>(
    () => ({ user, status, login, register, adoptTokens, updateLocale, updateProfile, logout }),
    [user, status, login, register, adoptTokens, updateLocale, updateProfile, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used inside AuthProvider')
  }
  return context
}
