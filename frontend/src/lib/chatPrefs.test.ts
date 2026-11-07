import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { autoScrollStorageKey, persistAutoScroll, readAutoScroll } from './chatPrefs'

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

describe('chatPrefs (autoscroll)', () => {
  beforeEach(() => {
    vi.stubGlobal('window', { localStorage: createStorage() })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keys are scoped to the user', () => {
    expect(autoScrollStorageKey('u1')).toBe('synchro.chat.autoScroll:u1')
    expect(autoScrollStorageKey(null)).toBeNull()
  })

  it('defaults to off when nothing is stored', () => {
    expect(readAutoScroll('u1')).toBe(false)
  })

  it('persists and reads the choice', () => {
    persistAutoScroll('u1', true)
    expect(readAutoScroll('u1')).toBe(true)
    persistAutoScroll('u1', false)
    expect(readAutoScroll('u1')).toBe(false)
  })

  it('keeps the choice isolated between users', () => {
    persistAutoScroll('u1', true)
    expect(readAutoScroll('u2')).toBe(false)
  })

  it('falls back safely when storage is unavailable', () => {
    vi.stubGlobal('window', undefined)
    expect(() => persistAutoScroll('u1', true)).not.toThrow()
    expect(readAutoScroll('u1')).toBe(false)
  })
})