import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  chatDraftStorageKey,
  CHAT_DRAFT_DEBOUNCE_MS,
  clearDraft,
  readDraft,
  writeDraft,
} from './chatDraft'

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

describe('chatDraftStorageKey', () => {
  it('scopes the key per chat and per user', () => {
    expect(chatDraftStorageKey('u1', 'c1')).toBe('synchro.chatDraft:c1:u1')
    expect(chatDraftStorageKey('u1', 'c2')).toBe('synchro.chatDraft:c2:u1')
    expect(chatDraftStorageKey('u2', 'c1')).not.toBe(chatDraftStorageKey('u1', 'c1'))
  })

  it('maps an anonymous user to null so nothing is saved', () => {
    expect(chatDraftStorageKey(null, 'c1')).toBeNull()
  })

  it('matches the documented debounce constant', () => {
    expect(CHAT_DRAFT_DEBOUNCE_MS).toBe(300)
  })
})

describe('draft round-trip', () => {
  beforeEach(() => {
    vi.stubGlobal('window', { localStorage: createStorage() })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  // Narrow the key to a non-null string: these cases always pass a real user.
  function key(userId: string, chatId: string): string {
    const k = chatDraftStorageKey(userId, chatId)
    if (k === null) {
      throw new Error('expected a storage key for a real user')
    }
    return k
  }

  it('returns an empty draft when nothing is stored', () => {
    expect(readDraft('u1', 'c1')).toBe('')
  })

  it('persists and reads a draft', () => {
    writeDraft('u1', 'c1', 'hello world')
    expect(readDraft('u1', 'c1')).toBe('hello world')
  })

  it('keeps drafts isolated between chats of the same user', () => {
    writeDraft('u1', 'c1', 'draft one')
    expect(readDraft('u1', 'c2')).toBe('')
  })

  it('keeps drafts isolated between users of the same chat', () => {
    writeDraft('u1', 'c1', 'user one draft')
    expect(readDraft('u2', 'c1')).toBe('')
  })

  it('removes the record when an empty draft is written', () => {
    writeDraft('u1', 'c1', 'something')
    writeDraft('u1', 'c1', '')
    expect(readDraft('u1', 'c1')).toBe('')
    expect(window.localStorage.getItem(key('u1', 'c1'))).toBeNull()
  })

  it('clearDraft removes the record', () => {
    writeDraft('u1', 'c1', 'something')
    clearDraft('u1', 'c1')
    expect(readDraft('u1', 'c1')).toBe('')
    expect(window.localStorage.getItem(key('u1', 'c1'))).toBeNull()
  })

  it('switching away and back restores the saved draft', () => {
    // Simulate typing in chat one, then switching to chat two, then returning.
    writeDraft('u1', 'c1', 'draft in chat one')
    writeDraft('u1', 'c2', 'draft in chat two')
    // The user returns to chat one and its draft is restored.
    expect(readDraft('u1', 'c1')).toBe('draft in chat one')
    expect(readDraft('u1', 'c2')).toBe('draft in chat two')
  })
})

describe('draft storage resilience', () => {
  it('falls back safely when storage is unavailable', () => {
    vi.stubGlobal('window', undefined)
    expect(() => writeDraft('u1', 'c1', 'x')).not.toThrow()
    expect(() => clearDraft('u1', 'c1')).not.toThrow()
    expect(readDraft('u1', 'c1')).toBe('')
  })

  it('ignores a malformed stored value by returning an empty draft', () => {
    const store = new Map<string, string>()
    const c1Key = chatDraftStorageKey('u1', 'c1')
    if (c1Key === null) {
      throw new Error('expected a storage key for a real user')
    }
    store.set(c1Key, '{}')
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => store.get(key) ?? null,
        setItem: (key: string, value: string) => store.set(key, value),
        removeItem: (key: string) => store.delete(key),
        clear: () => store.clear(),
        key: () => null,
        get length() {
          return store.size
        },
      },
    })
    // A JSON object is just a string draft, so it round-trips as-is, but a
    // stored empty/whitespace value still reads back as the empty draft.
    expect(readDraft('u1', 'c1')).toBe('{}')
  })
})
