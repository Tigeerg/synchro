import type { Tokens } from '../api/types'

const ACCESS_KEY = 'synchro.access_token'
const REFRESH_KEY = 'synchro.refresh_token'

interface StoredTokens {
  access: string | null
  refresh: string | null
}

let memoryTokens: StoredTokens = { access: null, refresh: null }

function getStorage(): Storage | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function readValue(key: string): string | null {
  const storage = getStorage()
  if (storage) {
    try {
      const value = storage.getItem(key)
      if (value) {
        return value
      }
    } catch {
      return null
    }
  }
  return key === ACCESS_KEY ? memoryTokens.access : memoryTokens.refresh
}

function writeValue(key: string, value: string | null): void {
  const storage = getStorage()
  if (storage) {
    try {
      if (value === null) {
        storage.removeItem(key)
      } else {
        storage.setItem(key, value)
      }
    } catch {
      // Memory fallback below keeps the session alive for this tab.
    }
  }
  if (key === ACCESS_KEY) {
    memoryTokens = { ...memoryTokens, access: value }
  } else {
    memoryTokens = { ...memoryTokens, refresh: value }
  }
}

export function readAccessToken(): string | null {
  return readValue(ACCESS_KEY)
}

export function readRefreshToken(): string | null {
  return readValue(REFRESH_KEY)
}

export function hasStoredTokens(): boolean {
  return Boolean(readAccessToken() ?? readRefreshToken())
}

export function writeTokens(tokens: Tokens): void {
  writeValue(ACCESS_KEY, tokens.access_token)
  writeValue(REFRESH_KEY, tokens.refresh_token)
}

export function clearTokens(): void {
  writeValue(ACCESS_KEY, null)
  writeValue(REFRESH_KEY, null)
}
