/**
 * Per-user desktop sidebar collapse preference kept in localStorage so it
 * survives reloads and is isolated between accounts on the same browser.
 * The mobile drawer is unaffected: collapsing only applies on lg+ screens.
 */

const COLLAPSED_PREFIX = 'synchro.sidebar.collapsed'

export function sidebarCollapsedKey(userId: string | null): string | null {
  return userId ? `${COLLAPSED_PREFIX}:${userId}` : null
}

/**
 * Read the collapse preference, defaulting to "expanded" (not collapsed).
 * This mirrors `chatPrefs`: the user never opts in, expanded is the safe base.
 */
export function readSidebarCollapsed(userId: string | null, fallback = false): boolean {
  const key = sidebarCollapsedKey(userId)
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

export function persistSidebarCollapsed(userId: string | null, collapsed: boolean): void {
  const key = sidebarCollapsedKey(userId)
  if (!key) {
    return
  }
  try {
    window.localStorage.setItem(key, collapsed ? '1' : '0')
  } catch {
    // Private mode or a disabled storage must not break the toggle.
  }
}