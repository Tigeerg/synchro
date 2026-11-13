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
    const { result } = renderHook(() => useChatFilesPanel('c1'))
    expect(result.current.open).toBe(false)
  })

  it('toggles open and persists the state per chat', () => {
    const { result } = renderHook(() => useChatFilesPanel('c1'))
    act(() => result.current.toggle())
    expect(result.current.open).toBe(true)
    expect(localStorage.getItem(chatFilesPanelStorageKey('c1'))).toBe('1')
  })

  it('closes and persists the closed state', () => {
    const { result } = renderHook(() => useChatFilesPanel('c1'))
    act(() => result.current.toggle())
    act(() => result.current.close())
    expect(result.current.open).toBe(false)
    expect(localStorage.getItem(chatFilesPanelStorageKey('c1'))).toBe('0')
  })

  it('toggles back to closed on a second toggle', () => {
    const { result } = renderHook(() => useChatFilesPanel('c1'))
    act(() => result.current.toggle())
    act(() => result.current.toggle())
    expect(result.current.open).toBe(false)
  })

  it('restores a stored-open state on a new mount', () => {
    localStorage.setItem(chatFilesPanelStorageKey('c1'), '1')
    const { result } = renderHook(() => useChatFilesPanel('c1'))
    expect(result.current.open).toBe(true)
  })

  it('restores the previously toggled state after unmount', () => {
    const first = renderHook(() => useChatFilesPanel('c1'))
    act(() => first.result.current.toggle())
    first.unmount()

    const second = renderHook(() => useChatFilesPanel('c1'))
    expect(second.result.current.open).toBe(true)
  })

  it('keeps state separate per chat', () => {
    const one = renderHook(() => useChatFilesPanel('c1'))
    act(() => one.result.current.toggle())
    one.unmount()

    const two = renderHook(() => useChatFilesPanel('c2'))
    expect(two.result.current.open).toBe(false)
  })

  it('stays closed and cannot open when disabled (flow)', () => {
    const { result } = renderHook(() => useChatFilesPanel('c1', true))
    act(() => result.current.toggle())
    expect(result.current.open).toBe(false)
  })
})