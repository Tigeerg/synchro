import { describe, expect, it } from 'vitest'
import {
  chatTabsStorageKey,
  closeChatTab,
  MAX_CHAT_TABS,
  nextTabAfterClose,
  normalizeChatTabs,
  upsertChatTab,
  type ChatTab,
} from './chatTabs'

function makeTabs(count: number): ChatTab[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `chat-${index}`,
    title: `Chat ${index}`,
    mode: 'standard' as const,
  }))
}

describe('upsertChatTab', () => {
  it('appends a new chat', () => {
    expect(upsertChatTab([], { id: 'a', title: 'A', mode: 'standard' })).toEqual([
      { id: 'a', title: 'A', mode: 'standard' },
    ])
  })

  it('updates the title and mode of an existing tab without moving it', () => {
    const tabs = makeTabs(2)
    const result = upsertChatTab(tabs, { id: 'chat-0', title: 'Renamed', mode: 'flow' })
    expect(result).toHaveLength(2)
    expect(result[0]).toEqual({ id: 'chat-0', title: 'Renamed', mode: 'flow' })
    expect(result[1].id).toBe('chat-1')
  })

  it('returns the same array reference when the tab is unchanged', () => {
    const tabs = makeTabs(1)
    expect(upsertChatTab(tabs, { id: 'chat-0', title: 'Chat 0', mode: 'standard' })).toBe(tabs)
  })

  it('closes the oldest tab when the cap is exceeded', () => {
    const tabs = makeTabs(MAX_CHAT_TABS)
    const result = upsertChatTab(tabs, { id: 'new', title: 'New', mode: 'standard' })
    expect(result).toHaveLength(MAX_CHAT_TABS)
    expect(result[0].id).toBe('chat-1')
    expect(result[result.length - 1].id).toBe('new')
    expect(result.some((tab) => tab.id === 'chat-0')).toBe(false)
  })
})

describe('closeChatTab', () => {
  it('removes the requested tab', () => {
    expect(closeChatTab(makeTabs(3), 'chat-1').map((tab) => tab.id)).toEqual([
      'chat-0',
      'chat-2',
    ])
  })

  it('is a no-op for an unknown id', () => {
    const tabs = makeTabs(2)
    expect(closeChatTab(tabs, 'missing').map((tab) => tab.id)).toEqual(['chat-0', 'chat-1'])
  })
})

describe('nextTabAfterClose', () => {
  it('picks the tab after the closed one', () => {
    const tabs = makeTabs(3)
    expect(nextTabAfterClose(tabs, 'chat-1')?.id).toBe('chat-2')
  })

  it('picks the tab before the closed one when it was last', () => {
    const tabs = makeTabs(3)
    expect(nextTabAfterClose(tabs, 'chat-2')?.id).toBe('chat-1')
  })

  it('picks the first remaining tab when closing the first one', () => {
    const tabs = makeTabs(3)
    expect(nextTabAfterClose(tabs, 'chat-0')?.id).toBe('chat-1')
  })

  it('does not resurrect the closed tab', () => {
    const tabs = makeTabs(3)
    const result = nextTabAfterClose(tabs, 'chat-1')
    const remaining = closeChatTab(tabs, 'chat-1')
    expect(remaining.some((tab) => tab.id === 'chat-1')).toBe(false)
    expect(result?.id).not.toBe('chat-1')
  })

  it('returns null when nothing remains', () => {
    expect(nextTabAfterClose(makeTabs(1), 'chat-0')).toBeNull()
    expect(nextTabAfterClose([], 'missing')).toBeNull()
  })

  it('falls back to the last tab for an unknown id', () => {
    const tabs = makeTabs(2)
    expect(nextTabAfterClose(tabs, 'missing')?.id).toBe('chat-1')
  })
})

describe('normalizeChatTabs', () => {
  it('parses a valid stored list', () => {
    const parsed = JSON.parse('[{"id":"a","title":"A","mode":"flow"}]')
    expect(normalizeChatTabs(parsed)).toEqual([{ id: 'a', title: 'A', mode: 'flow' }])
  })

  it('drops malformed entries and resets unknown modes', () => {
    const parsed = JSON.parse(
      '[{"id":"a","title":"A","mode":"flow"},{"id":5},{"title":"no id"}]',
    )
    expect(normalizeChatTabs(parsed)).toEqual([{ id: 'a', title: 'A', mode: 'flow' }])
  })

  it('caps restored tabs at the maximum', () => {
    const tabs = makeTabs(MAX_CHAT_TABS + 4)
    expect(normalizeChatTabs(tabs)).toHaveLength(MAX_CHAT_TABS)
  })

  it('returns an empty list for non-arrays', () => {
    expect(normalizeChatTabs(null)).toEqual([])
    expect(normalizeChatTabs({})).toEqual([])
  })
})

describe('chatTabsStorageKey', () => {
  it('scopes the storage key to the user id', () => {
    expect(chatTabsStorageKey('user-a')).toBe('synchro.openChatTabs:user-a')
    expect(chatTabsStorageKey('user-b')).toBe('synchro.openChatTabs:user-b')
    expect(chatTabsStorageKey('user-a')).not.toBe(chatTabsStorageKey('user-b'))
  })

  it('maps an anonymous user to null so nothing is read or saved', () => {
    expect(chatTabsStorageKey(null)).toBeNull()
  })
})