import { useCallback, useEffect, useState } from 'react'
import {
  CHAT_TABS_STORAGE_PREFIX,
  chatTabsStorageKey,
  closeChatTab,
  normalizeChatTabs,
  upsertChatTab,
  type ChatTab,
  type ChatTabInput,
} from '../lib/chatTabs'

const LEGACY_STORAGE_KEY = CHAT_TABS_STORAGE_PREFIX

export type { ChatTab, ChatTabInput } from '../lib/chatTabs'

export interface ChatTabsState {
  tabs: ChatTab[]
  upsert: (tab: ChatTabInput) => void
  close: (id: string) => void
}

function readStoredTabs(key: string): ChatTab[] {
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) {
      return []
    }
    return normalizeChatTabs(JSON.parse(raw))
  } catch {
    return []
  }
}

function persistTabs(key: string, tabs: ChatTab[]): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(tabs))
  } catch {
    // Private mode or a disabled storage must not break tab management.
  }
}

/**
 * Reads the user's tabs, migrating any leftover data from the old shared
 * (pre-multiuser) key and then deleting it so it can never surface for a
 * different account in the same browser.
 */
function readTabsForUser(userId: string | null): ChatTab[] {
  const key = chatTabsStorageKey(userId)
  if (!key) {
    // Tear down the legacy shared key on logout so it cannot leak next login.
    try {
      window.localStorage.removeItem(LEGACY_STORAGE_KEY)
    } catch {
      // Ignore storage failures here.
    }
    return []
  }

  let tabs = readStoredTabs(key)
  if (tabs.length === 0) {
    tabs = readStoredTabs(LEGACY_STORAGE_KEY)
  }
  try {
    window.localStorage.removeItem(LEGACY_STORAGE_KEY)
  } catch {
    // Ignore storage failures here.
  }
  if (tabs.length > 0) {
    persistTabs(key, tabs)
  }
  return tabs
}

export function useChatTabs(userId: string | null): ChatTabsState {
  const [tabs, setTabs] = useState<ChatTab[]>(() =>
    typeof window === 'undefined' ? [] : readTabsForUser(userId),
  )

  // Re-read the tabs whenever the active user changes (login, logout, switch).
  useEffect(() => {
    if (typeof window !== 'undefined') {
      setTabs(readTabsForUser(userId))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId])

  const key = chatTabsStorageKey(userId)
  useEffect(() => {
    if (!key) {
      return
    }
    persistTabs(key, tabs)
  }, [key, tabs])

  const upsert = useCallback((tab: ChatTabInput): void => {
    setTabs((current) => upsertChatTab(current, tab))
  }, [])

  const close = useCallback((id: string): void => {
    setTabs((current) => closeChatTab(current, id))
  }, [])

  return { tabs, upsert, close }
}