import type { ConversationMode } from '../api/types'

export const MAX_CHAT_TABS = 8

export const CHAT_TABS_STORAGE_PREFIX = 'synchro.openChatTabs'

/**
 * Per-user localStorage key. A `null` user (anonymous) maps to `null` so no
 * tab data is read or written for it, preventing cross-account leakage.
 */
export function chatTabsStorageKey(userId: string | null): string | null {
  return userId ? `${CHAT_TABS_STORAGE_PREFIX}:${userId}` : null
}

export interface ChatTab {
  id: string
  title: string
  mode: ConversationMode
}

export interface ChatTabInput {
  id: string
  title: string
  mode: ConversationMode
}

/**
 * Normalize an unknown localStorage payload into a valid tab list. Unknown
 * shapes are dropped; the list is capped so restored data can never overflow.
 */
export function normalizeChatTabs(value: unknown): ChatTab[] {
  if (!Array.isArray(value)) {
    return []
  }
  return value
    .filter((entry): entry is Record<string, unknown> =>
      typeof entry === 'object' && entry !== null,
    )
    .filter((entry) => typeof entry.id === 'string' && entry.id.length > 0)
    .slice(0, MAX_CHAT_TABS)
    .map((entry) => ({
      id: entry.id as string,
      title: typeof entry.title === 'string' ? (entry.title as string) : '',
      mode: entry.mode === 'flow' ? 'flow' : 'standard',
    }))
}

/**
 * Add or refresh a tab without moving it. When the tab is already present and
 * its meta is unchanged, the same array is returned so React can bail out.
 */
export function upsertChatTab(tabs: ChatTab[], tab: ChatTabInput): ChatTab[] {
  const index = tabs.findIndex((entry) => entry.id === tab.id)
  if (index !== -1) {
    const existing = tabs[index]
    if (existing.title === tab.title && existing.mode === tab.mode) {
      return tabs
    }
    const next = tabs.slice()
    next[index] = { ...existing, title: tab.title, mode: tab.mode }
    return next
  }
  const next = [...tabs, { id: tab.id, title: tab.title, mode: tab.mode }]
  // On overflow keep only the most recent MAX_CHAT_TABS tabs ("close the oldest").
  return next.length <= MAX_CHAT_TABS ? next : next.slice(next.length - MAX_CHAT_TABS)
}

export function closeChatTab(tabs: ChatTab[], id: string): ChatTab[] {
  return tabs.filter((entry) => entry.id !== id)
}

/**
 * Pick the tab to open after closing `id`. Prefers the tab that took the closed
 * one's place (the one right after it), then the one before it when it was last,
 * then the only remaining tab. Returns null when nothing is left. Used by the
 * chat page before closing so navigation targets a stable neighbor.
 */
export function nextTabAfterClose(tabs: ChatTab[], id: string): ChatTab | null {
  const closedIndex = tabs.findIndex((tab) => tab.id === id)
  const remaining = tabs.filter((tab) => tab.id !== id)
  if (remaining.length === 0) {
    return null
  }
  return remaining[closedIndex] ?? remaining[closedIndex - 1] ?? remaining[remaining.length - 1]
}