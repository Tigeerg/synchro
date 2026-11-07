import { describe, expect, it } from 'vitest'
import {
  normalizeTheme,
  readTheme,
  resolveTheme,
  themeStorageKey,
  writeTheme,
} from './theme'

class MemoryStorage implements Storage {
  private map = new Map<string, string>()

  get length(): number {
    return this.map.size
  }

  clear(): void {
    this.map.clear()
  }

  getItem(key: string): string | null {
    return this.map.get(key) ?? null
  }

  key(index: number): string | null {
    return Array.from(this.map.keys())[index] ?? null
  }

  removeItem(key: string): void {
    this.map.delete(key)
  }

  setItem(key: string, value: string): void {
    this.map.set(key, value)
  }
}

describe('themeStorageKey', () => {
  it('is per-user and shared when anonymous', () => {
    expect(themeStorageKey(null)).toBe('synchro.theme')
    expect(themeStorageKey('u1')).toBe('synchro.theme:u1')
    expect(themeStorageKey('u2')).toBe('synchro.theme:u2')
    expect(themeStorageKey('u1')).not.toBe(themeStorageKey('u2'))
    expect(themeStorageKey(null)).not.toBe(themeStorageKey('u1'))
  })
})

describe('normalizeTheme', () => {
  it('accepts only the three valid settings', () => {
    expect(normalizeTheme('system')).toBe('system')
    expect(normalizeTheme('dark')).toBe('dark')
    expect(normalizeTheme('light')).toBe('light')
    expect(normalizeTheme('blue')).toBeNull()
    expect(normalizeTheme('')).toBeNull()
    expect(normalizeTheme(null)).toBeNull()
  })
})

describe('readTheme / writeTheme', () => {
  it('defaults to system when nothing is stored', () => {
    expect(readTheme('u1', new MemoryStorage())).toBe('system')
    expect(readTheme(null, new MemoryStorage())).toBe('system')
  })

  it('round-trips a stored preference per user', () => {
    const storage = new MemoryStorage()
    expect(readTheme('u1', storage)).toBe('system')
    writeTheme('u1', 'light', storage)
    writeTheme('u2', 'dark', storage)
    expect(readTheme('u1', storage)).toBe('light')
    expect(readTheme('u2', storage)).toBe('dark')
    // Anonymous scope does not leak into the user scope.
    expect(readTheme(null, storage)).toBe('system')
  })

  it('falls back gracefully on invalid stored values', () => {
    const storage = new MemoryStorage()
    storage.setItem(themeStorageKey('u1'), 'neon')
    expect(readTheme('u1', storage)).toBe('system')
  })

  it('survives a throwing storage', () => {
    const bad = {
      getItem: () => {
        throw new Error('no storage')
      },
      setItem: () => {
        throw new Error('no storage')
      },
    }
    expect(readTheme('u1', bad)).toBe('system')
    expect(() => writeTheme('u1', 'dark', bad)).not.toThrow()
  })
})

describe('resolveTheme', () => {
  it('uses the system preference when setting is system', () => {
    expect(resolveTheme('system', true)).toBe('dark')
    expect(resolveTheme('system', false)).toBe('light')
  })

  it('honours an explicit override', () => {
    expect(resolveTheme('dark', false)).toBe('dark')
    expect(resolveTheme('light', true)).toBe('light')
  })
})