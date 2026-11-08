import type { ChatTab } from './chatTabs'

export const SPLIT_PANE_STORAGE_PREFIX = 'synchro.chat.splitPane'

/**
 * Per-user localStorage key for the second-chat choice of the split view. A
 * `null` user (anonymous) maps to `null` so nothing is read or written for it,
 * preventing cross-account leakage.
 */
export function splitPaneStorageKey(userId: string | null): string | null {
  return userId ? `${SPLIT_PANE_STORAGE_PREFIX}:${userId}` : null
}

/**
 * The open tabs that can be shown in the side-by-side panel: every open tab
 * except the active one, so the two panes never show the same chat twice.
 */
export function availableSplitTabs(
  tabs: ChatTab[],
  activeId: string | undefined,
): ChatTab[] {
  if (!activeId) {
    return tabs
  }
  return tabs.filter((tab) => tab.id !== activeId)
}

/**
 * Decide whether a stored second-chat id still makes sense to restore: it must
 * be a real open tab and differ from the active chat. Returns null otherwise.
 */
export function resolveSplitId(
  storedId: string | null,
  tabs: ChatTab[],
  activeId: string | undefined,
): string | null {
  if (!storedId || !activeId || storedId === activeId) {
    return null
  }
  return tabs.some((tab) => tab.id === storedId) ? storedId : null
}

/** Read and validate the stored second-chat id from the given storage key. */
export function readSplitIdFromKey(key: string): string | null {
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) {
      return null
    }
    const parsed: unknown = JSON.parse(raw)
    return typeof parsed === 'string' && parsed.length > 0 ? parsed : null
  } catch {
    return null
  }
}

/** Persist (or clear) the second-chat id for the given storage key. */
export function writeSplitIdToKey(key: string, id: string | null): void {
  try {
    if (id) {
      window.localStorage.setItem(key, JSON.stringify(id))
    } else {
      window.localStorage.removeItem(key)
    }
  } catch {
    // Private mode or a disabled storage must not break the split view.
  }
}
