import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  persistSidebarCollapsed,
  readSidebarCollapsed,
  sidebarCollapsedKey,
} from './sidebarPrefs'

function createStorage(): Storage {
  const store = new Map<string, string>()
  return {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => {
      store.set(key, value)
    },
    removeItem: (key) => {
      store.delete(key)
    },
    clear: () => store.clear(),
    key: () => null,
    get length() {
      return store.size
    },
  }
}

describe('sidebarPrefs (desktop collapse)', () => {
  beforeEach(() => {
    vi.stubGlobal('window', { localStorage: createStorage() })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keys are scoped to the user', () => {
    expect(sidebarCollapsedKey('u1')).toBe('synchro.sidebar.collapsed:u1')
    expect(sidebarCollapsedKey(null)).toBeNull()
  })

  it('defaults to expanded when nothing is stored', () => {
    expect(readSidebarCollapsed('u1')).toBe(false)
  })

  it('persists and reads the choice', () => {
    persistSidebarCollapsed('u1', true)
    expect(readSidebarCollapsed('u1')).toBe(true)
    persistSidebarCollapsed('u1', false)
    expect(readSidebarCollapsed('u1')).toBe(false)
  })

  it('keeps the choice isolated between users', () => {
    persistSidebarCollapsed('u1', true)
    expect(readSidebarCollapsed('u2')).toBe(false)
  })

  it('honours an explicit fallback when nothing is stored', () => {
    expect(readSidebarCollapsed('u1', true)).toBe(true)
  })

  it('falls back safely when storage is unavailable', () => {
    vi.stubGlobal('window', undefined)
    expect(() => persistSidebarCollapsed('u1', true)).not.toThrow()
    expect(readSidebarCollapsed('u1')).toBe(false)
  })
})