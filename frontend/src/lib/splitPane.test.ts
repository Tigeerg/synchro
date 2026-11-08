import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ChatTab } from './chatTabs'
import {
  availableSplitTabs,
  readSplitIdFromKey,
  resolveSplitId,
  splitPaneStorageKey,
  writeSplitIdToKey,
} from './splitPane'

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

describe('splitPaneStorageKey', () => {
  it('scopes the storage key to the user id', () => {
    expect(splitPaneStorageKey('user-a')).toBe('synchro.chat.splitPane:user-a')
    expect(splitPaneStorageKey('user-b')).toBe('synchro.chat.splitPane:user-b')
    expect(splitPaneStorageKey('user-a')).not.toBe(splitPaneStorageKey('user-b'))
  })

  it('maps an anonymous user to null so nothing is persisted', () => {
    expect(splitPaneStorageKey(null)).toBeNull()
  })
})

describe('availableSplitTabs', () => {
  it('excludes the active chat from the selectable set', () => {
    const tabs = makeTabs(3)
    const available = availableSplitTabs(tabs, 'chat-1')
    expect(available.map((tab) => tab.id)).toEqual(['chat-0', 'chat-2'])
  })

  it('keeps all tabs when there is no active chat', () => {
    expect(availableSplitTabs(makeTabs(2), undefined).map((tab) => tab.id)).toEqual([
      'chat-0',
      'chat-1',
    ])
  })

  it('returns an empty list when only the active chat is open', () => {
    expect(availableSplitTabs(makeTabs(1), 'chat-0')).toEqual([])
  })
})

describe('resolveSplitId', () => {
  const tabs = makeTabs(3)

  it('returns the stored id when it is an open tab other than the active one', () => {
    expect(resolveSplitId('chat-2', tabs, 'chat-0')).toBe('chat-2')
  })

  it('returns null when the stored id is the active chat', () => {
    expect(resolveSplitId('chat-1', tabs, 'chat-1')).toBeNull()
  })

  it('returns null when the stored id is no longer an open tab', () => {
    expect(resolveSplitId('chat-99', tabs, 'chat-0')).toBeNull()
  })

  it('returns null for a missing or empty stored id', () => {
    expect(resolveSplitId(null, tabs, 'chat-0')).toBeNull()
    expect(resolveSplitId('', tabs, 'chat-0')).toBeNull()
  })

  it('returns null without an active chat', () => {
    expect(resolveSplitId('chat-2', tabs, undefined)).toBeNull()
  })
})

describe('split id storage helpers', () => {
  beforeEach(() => {
    vi.stubGlobal('window', { localStorage: createStorage() })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('persists and reads the second-chat id', () => {
    const key = 'synchro.chat.splitPane:u1'
    writeSplitIdToKey(key, 'chat-2')
    expect(readSplitIdFromKey(key)).toBe('chat-2')
  })

  it('clears the stored id when null is written', () => {
    const key = 'synchro.chat.splitPane:u1'
    writeSplitIdToKey(key, 'chat-2')
    writeSplitIdToKey(key, null)
    expect(readSplitIdFromKey(key)).toBeNull()
  })

  it('rejects non-string payloads', () => {
    const key = 'synchro.chat.splitPane:u1'
    window.localStorage.setItem(key, JSON.stringify({ id: 'chat-2' }))
    expect(readSplitIdFromKey(key)).toBeNull()
  })

  it('falls back safely when storage is unavailable', () => {
    vi.stubGlobal('window', undefined)
    expect(() => writeSplitIdToKey('k', 'chat-2')).not.toThrow()
    expect(readSplitIdFromKey('k')).toBeNull()
  })
})
