// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { ChatTab } from '../lib/chatTabs'
import { useSplitPane } from './useSplitPane'

function makeTabs(count: number): ChatTab[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `chat-${index}`,
    title: `Chat ${index}`,
    mode: 'standard' as const,
  }))
}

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

describe('useSplitPane', () => {
  const localStorage = createStorage()

  beforeEach(() => {
    localStorage.clear()
    Object.defineProperty(window, 'localStorage', { value: localStorage, configurable: true })
  })

  it('starts closed without a stored selection', () => {
    const tabs = makeTabs(3)
    const { result } = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    expect(result.current.open).toBe(false)
    expect(result.current.secondId).toBeNull()
  })

  it('opens the split and selects another chat', () => {
    const tabs = makeTabs(3)
    const { result } = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => result.current.openSplit())
    expect(result.current.open).toBe(true)
    expect(result.current.secondId).toBe('chat-1')
  })

  it('selects a specific chat and opens the panel', () => {
    const tabs = makeTabs(3)
    const { result } = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => result.current.select('chat-2'))
    expect(result.current.open).toBe(true)
    expect(result.current.secondId).toBe('chat-2')
  })

  it('closes the panel but keeps the selection for a later reopen', () => {
    const tabs = makeTabs(3)
    const { result } = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => result.current.select('chat-2'))
    act(() => result.current.closeSplit())
    expect(result.current.open).toBe(false)
    expect(result.current.secondId).toBe('chat-2')
    act(() => result.current.openSplit())
    expect(result.current.open).toBe(true)
    expect(result.current.secondId).toBe('chat-2')
  })

  it('does not open when there is no other chat available', () => {
    const { result } = renderHook(() => useSplitPane('u1', makeTabs(1), 'chat-0'))
    act(() => result.current.openSplit())
    expect(result.current.open).toBe(false)
    expect(result.current.secondId).toBeNull()
  })

  it('persists the selection per user and restores it on a new mount', () => {
    const tabs = makeTabs(3)
    const first = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => first.result.current.select('chat-2'))
    first.unmount()

    const second = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    expect(second.result.current.open).toBe(true)
    expect(second.result.current.secondId).toBe('chat-2')
  })

  it('does not restore an open panel after the user closed it', () => {
    const tabs = makeTabs(3)
    const first = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => first.result.current.select('chat-2'))
    act(() => first.result.current.closeSplit())
    first.unmount()

    const second = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    expect(second.result.current.open).toBe(false)
  })

  it('restores only when the stored chat still exists and is not the active one', () => {
    const tabs = makeTabs(3)
    const first = renderHook(() => useSplitPane('u1', tabs, 'chat-1'))
    act(() => first.result.current.select('chat-2'))
    first.unmount()

    // The stored second chat is now the active chat -> nothing restores.
    const second = renderHook(() => useSplitPane('u1', tabs, 'chat-2'))
    expect(second.result.current.open).toBe(false)
    expect(second.result.current.secondId).toBeNull()
  })

  it('keeps selections isolated between users', () => {
    const tabs = makeTabs(3)
    const first = renderHook(() => useSplitPane('u1', tabs, 'chat-0'))
    act(() => first.result.current.select('chat-2'))
    first.unmount()

    const other = renderHook(() => useSplitPane('u2', tabs, 'chat-0'))
    expect(other.result.current.open).toBe(false)
    expect(other.result.current.secondId).toBeNull()
  })

  it('resets and closes when the selected tab is closed', () => {
    const firstTabs = makeTabs(3)
    const { result, rerender } = renderHook(
      ({ tabs, activeId }: { tabs: ChatTab[]; activeId: string }) =>
        useSplitPane('u1', tabs, activeId),
      { initialProps: { tabs: firstTabs, activeId: 'chat-0' } },
    )
    act(() => result.current.select('chat-2'))
    expect(result.current.open).toBe(true)

    // The 'chat-2' tab is closed, leaving only chat-0.
    rerender({ tabs: makeTabs(1), activeId: 'chat-0' })
    expect(result.current.open).toBe(false)
    expect(result.current.secondId).toBeNull()
  })

  it('resets and closes when the selected tab becomes the active chat', () => {
    const tabs = makeTabs(3)
    const { result, rerender } = renderHook(
      ({ activeId }: { activeId: string }) => useSplitPane('u1', tabs, activeId),
      { initialProps: { activeId: 'chat-0' } },
    )
    act(() => result.current.select('chat-2'))
    expect(result.current.open).toBe(true)

    // The user switches to the chat shown in the second panel.
    rerender({ activeId: 'chat-2' })
    expect(result.current.open).toBe(false)
    expect(result.current.secondId).toBeNull()
  })

  it('re-reads the stored choice when the user changes', () => {
    const tabs = makeTabs(3)
    const first = renderHook(({ userId }) => useSplitPane(userId, tabs, 'chat-0'), {
      initialProps: { userId: 'u1' as string | null },
    })
    act(() => first.result.current.select('chat-1'))

    const { result } = renderHook(({ userId }) => useSplitPane(userId, tabs, 'chat-0'), {
      initialProps: { userId: 'u2' as string | null },
    })
    expect(result.current.open).toBe(false)

    // Now u1's choice applies when they switch back in.
    act(() => first.rerender({ userId: 'u1' }))
    expect(first.result.current.open).toBe(true)
  })
})
