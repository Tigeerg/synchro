// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useSidebarCollapsed } from './useSidebarCollapsed'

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

describe('useSidebarCollapsed', () => {
  const localStorage = createStorage()

  beforeEach(() => {
    localStorage.clear()
    Object.defineProperty(window, 'localStorage', { value: localStorage, configurable: true })
  })

  it('starts expanded by default', () => {
    const { result } = renderHook(() => useSidebarCollapsed('u1'))
    expect(result.current.collapsed).toBe(false)
  })

  it('toggles the state and persists it per user', () => {
    const { result } = renderHook(() => useSidebarCollapsed('u1'))
    expect(result.current.collapsed).toBe(false)

    act(() => result.current.toggleCollapsed())
    expect(result.current.collapsed).toBe(true)
    expect(window.localStorage.getItem('synchro.sidebar.collapsed:u1')).toBe('1')

    act(() => result.current.toggleCollapsed())
    expect(result.current.collapsed).toBe(false)
    expect(window.localStorage.getItem('synchro.sidebar.collapsed:u1')).toBe('0')
  })

  it('restores a persisted collapsed state on mount', () => {
    localStorage.setItem('synchro.sidebar.collapsed:u1', '1')
    const { result } = renderHook(() => useSidebarCollapsed('u1'))
    expect(result.current.collapsed).toBe(true)
  })

  it('re-reads the preference when the user changes', () => {
    const { result, rerender } = renderHook(({ userId }) => useSidebarCollapsed(userId), {
      initialProps: { userId: 'u1' as string | null },
    })
    act(() => result.current.toggleCollapsed())
    expect(result.current.collapsed).toBe(true)

    // A different user's stored state applies when they switch in.
    localStorage.setItem('synchro.sidebar.collapsed:u2', '1')
    rerender({ userId: 'u2' })
    expect(result.current.collapsed).toBe(true)

    // A user without a stored choice returns to expanded.
    rerender({ userId: 'u3' })
    expect(result.current.collapsed).toBe(false)
  })
})