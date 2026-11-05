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
import { clearTokens, hasStoredTokens, readAccessToken, readRefreshToken, writeTokens } from './tokens'

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated'

interface AuthContextValue {
  user: User | null
  status: AuthStatus
  login: (email: string, password: string) => Promise<void>
  register: (payload: RegisterRequest) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }): JSX.Element {
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState<AuthStatus>('loading')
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
  }, [])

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

  const login = useCallback(async (email: string, password: string): Promise<void> => {
    const response = await authApi.login({ email: email.trim(), password })
    writeTokens(response.tokens)
    setUser(response.user)
    setStatus('authenticated')
  }, [])

  const register = useCallback(async (payload: RegisterRequest): Promise<void> => {
    const response = await authApi.register({
      ...payload,
      email: payload.email.trim(),
      display_name: payload.display_name?.trim() || undefined,
    })
    writeTokens(response.tokens)
    setUser(response.user)
    setStatus('authenticated')
  }, [])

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
    () => ({ user, status, login, register, logout }),
    [user, status, login, register, logout],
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
