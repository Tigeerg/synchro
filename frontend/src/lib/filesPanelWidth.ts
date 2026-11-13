/**
 * Desktop width of the chat files panel, kept in localStorage so the user's
 * drag-resize survives reloads. Applied only on lg+ screens; the mobile drawer
 * keeps its fixed width.
 */

const WIDTH_PREFIX = 'synchro.filesPanel.width'

export const FILES_PANEL_MIN = 240
export const FILES_PANEL_MAX = 560
export const FILES_PANEL_DEFAULT = 320

function key(userId: string | null): string | null {
  return userId ? `${WIDTH_PREFIX}:${userId}` : null
}

export function clampFilesPanelWidth(value: number): number {
  if (!Number.isFinite(value)) {
    return FILES_PANEL_DEFAULT
  }
  return Math.min(FILES_PANEL_MAX, Math.max(FILES_PANEL_MIN, Math.round(value)))
}

export function readFilesPanelWidth(userId: string | null): number {
  const storageKey = key(userId)
  if (!storageKey) {
    return FILES_PANEL_DEFAULT
  }
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (raw === null) {
      return FILES_PANEL_DEFAULT
    }
    return clampFilesPanelWidth(Number(raw))
  } catch {
    return FILES_PANEL_DEFAULT
  }
}

export function persistFilesPanelWidth(userId: string | null, width: number): void {
  const storageKey = key(userId)
  if (!storageKey) {
    return
  }
  try {
    window.localStorage.setItem(storageKey, String(clampFilesPanelWidth(width)))
  } catch {
    // Private mode or disabled storage must not break resizing.
  }
}
