/**
 * Per-user chat preferences kept in localStorage so they survive reloads and
 * are isolated between accounts on the same browser.
 */

const AUTO_SCROLL_PREFIX = 'synchro.chat.autoScroll'

export function autoScrollStorageKey(userId: string | null): string | null {
  return userId ? `${AUTO_SCROLL_PREFIX}:${userId}` : null
}

/** Read the autoscroll preference, defaulting to off. */
export function readAutoScroll(userId: string | null, fallback = false): boolean {
  const key = autoScrollStorageKey(userId)
  if (!key) {
    return fallback
  }
  try {
    const raw = window.localStorage.getItem(key)
    return raw === null ? fallback : raw === '1'
  } catch {
    return fallback
  }
}

export function persistAutoScroll(userId: string | null, enabled: boolean): void {
  const key = autoScrollStorageKey(userId)
  if (!key) {
    return
  }
  try {
    window.localStorage.setItem(key, enabled ? '1' : '0')
  } catch {
    // Private mode or a disabled storage must not break the setting.
  }
}