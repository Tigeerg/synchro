import i18n from '../i18n'
import { ApiError, errorFromResponse, isAbortError } from './errors'
import type { Tokens } from './types'
import { clearTokens, readAccessToken, readRefreshToken, writeTokens } from '../auth/tokens'

export const AUTH_EXPIRED_EVENT = 'synchro:auth-expired'

// The most recent X-Request-ID seen from the server; attached to bug reports so
// the owner can jump straight to the matching log lines.
let lastRequestId: string | null = null

function rememberRequestId(response: Response): void {
  const id = response.headers.get('x-request-id')
  if (id) {
    lastRequestId = id
  }
}

export function getLastRequestId(): string | null {
  return lastRequestId
}

const configuredBase: unknown = import.meta.env.VITE_API_URL
export const API_BASE_URL =
  typeof configuredBase === 'string' && configuredBase.trim()
    ? configuredBase.trim().replace(/\/+$/, '')
    : '/api/v1'

const NO_REFRESH_PATHS = ['/auth/login', '/auth/register', '/auth/refresh']
const AUTH_PATHS = ['/auth/login', '/auth/register', '/auth/refresh']

let refreshPromise: Promise<boolean> | null = null

function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path
  }
  return `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseTokens(payload: unknown): Tokens | null {
  if (!isRecord(payload)) {
    return null
  }
  const access = payload['access_token']
  const refresh = payload['refresh_token']
  const expires = payload['expires_in']
  if (typeof access !== 'string' || typeof refresh !== 'string') {
    return null
  }
  return {
    access_token: access,
    refresh_token: refresh,
    token_type: 'bearer',
    expires_in: typeof expires === 'number' ? expires : 0,
  }
}

// The frozen contract says `{tokens}` for /auth/refresh, while the backend
// returns the token pair directly. Accept both shapes.
function extractTokensPayload(payload: unknown): unknown {
  if (isRecord(payload) && isRecord(payload['tokens'])) {
    return payload['tokens']
  }
  return null
}

export function expireSession(): void {
  clearTokens()
  window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
}

async function performRefresh(): Promise<boolean> {
  const refreshToken = readRefreshToken()
  if (!refreshToken) {
    return false
  }

  let response: Response
  try {
    response = await fetch(apiUrl('/auth/refresh'), {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }
    // Keep the stored session: a temporary network failure is not an invalid token.
    return false
  }

  if (!response.ok) {
    if (response.status === 401 || response.status === 403) {
      expireSession()
    }
    return false
  }

  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    return false
  }

  const tokens = parseTokens(payload) ?? parseTokens(extractTokensPayload(payload))
  if (!tokens) {
    expireSession()
    return false
  }
  writeTokens(tokens)
  return true
}

export function refreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = performRefresh().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

async function fetchWithAuth(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  const accessToken = readAccessToken()
  if (accessToken) {
    headers.set('Authorization', `Bearer ${accessToken}`)
  }
  try {
    return await fetch(apiUrl(path), { ...init, headers })
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }
    throw new ApiError(i18n.t('errors.network'), 0, 'network')
  }
}

export async function authFetch(
  path: string,
  init: RequestInit = {},
  allowRefresh = true,
): Promise<Response> {
  const canRefresh = allowRefresh && !NO_REFRESH_PATHS.some((prefix) => path.startsWith(prefix))
  let response = await fetchWithAuth(path, init)
  rememberRequestId(response)

  if (response.status === 401 && canRefresh) {
    const refreshed = await refreshSession()
    if (refreshed) {
      response = await fetchWithAuth(path, init)
      rememberRequestId(response)
    }
  }

  const isAuthPath = AUTH_PATHS.some((prefix) => path.startsWith(prefix))
  if (response.status === 401 && !isAuthPath) {
    expireSession()
  }

  return response
}

export async function publicRequest<T>(path: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(apiUrl(path), { headers: { Accept: 'application/json' } })
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }
    throw new ApiError(i18n.t('errors.network'), 0, 'network')
  }
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError(i18n.t('errors.unexpectedResponse'), response.status)
  }
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await authFetch(path, { ...init, headers })
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  if (response.status === 204) {
    return undefined as T
  }

  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError(i18n.t('errors.unexpectedResponse'), response.status)
  }
}
