// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { chatFilesPanelStorageKey } from '../lib/chatFilesPanel'
import { useChatFilesPanel } from './useChatFilesPanel'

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

const localStorage = createStorage()

beforeEach(() => {
  localStorage.clear()
  Object.defineProperty(window, 'localStorage', { value: localStorage, configurable: true })
})

describe('useChatFilesPanel', () => {
  it('starts closed by default', () => {
    const { result } = renderHook(() => useChatFilesPanel())
    expect(result.current.open).toBe(false)
  })

  it('toggles open and persists the state', () => {
    const { result } = renderHook(() => useChatFilesPanel())
    act(() => result.current.toggle())
    expect(result.current.open).toBe(true)
    expect(localStorage.getItem(chatFilesPanelStorageKey())).toBe('1')
  })

  it('closes and persists the closed state', () => {
    const { result } = renderHook(() => useChatFilesPanel())
    act(() => result.current.toggle())
    act(() => result.current.close())
    expect(result.current.open).toBe(false)
    expect(localStorage.getItem(chatFilesPanelStorageKey())).toBe('0')
  })

  it('toggles back to closed on a second toggle', () => {
    const { result } = renderHook(() => useChatFilesPanel())
    act(() => result.current.toggle())
    act(() => result.current.toggle())
    expect(result.current.open).toBe(false)
  })

  it('restores a stored-open state on a new mount', () => {
    localStorage.setItem(chatFilesPanelStorageKey(), '1')
    const { result } = renderHook(() => useChatFilesPanel())
    expect(result.current.open).toBe(true)
  })

  it('restores the previously toggled state after unmount', () => {
    const first = renderHook(() => useChatFilesPanel())
    act(() => first.result.current.toggle())
    first.unmount()

    const second = renderHook(() => useChatFilesPanel())
    expect(second.result.current.open).toBe(true)
  })
})