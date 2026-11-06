export const PRESET_SECTION_STORAGE_PREFIX = 'synchro.presetSectionOpen'

/**
 * Per-user localStorage key for the preset section's open/closed state. A null
 * user (anonymous) maps to null so nothing is read or written, mirroring the
 * tab storage and preventing cross-account leakage.
 */
export function presetSectionStorageKey(userId: string | null): string | null {
  return userId ? `${PRESET_SECTION_STORAGE_PREFIX}:${userId}` : null
}

export function readPresetSectionOpen(storageKey: string | null, fallback: boolean): boolean {
  if (!storageKey) {
    return fallback
  }
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (raw === null) {
      return fallback
    }
    return raw === '1'
  } catch {
    return fallback
  }
}

export function writePresetSectionOpen(storageKey: string | null, open: boolean): void {
  if (!storageKey) {
    return
  }
  try {
    window.localStorage.setItem(storageKey, open ? '1' : '0')
  } catch {
    // Private mode or a disabled storage must not break the toggle.
  }
}