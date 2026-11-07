/**
 * Theme preference helpers (Step 2.6.1 - light theme).
 *
 * The setting is `system | dark | light`, default `system` (follows the OS
 * `prefers-color-scheme`). It is persisted per-user in localStorage the same
 * way `chatPrefs` does, and applied by setting `data-theme` on `<html>`
 * without a page reload. Pure functions stay dependency-free for unit tests.
 */

export type ThemeSetting = 'system' | 'dark' | 'light'
export type ResolvedTheme = 'dark' | 'light'

export const THEME_SETTINGS: readonly ThemeSetting[] = ['system', 'dark', 'light']

export const THEME_STORAGE_PREFIX = 'synchro.theme'

export interface KVStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

function getBrowserStorage(): KVStorage | null {
  if (typeof window === 'undefined') {
    return null
  }
  try {
    return window.localStorage
  } catch {
    return null
  }
}

/** Per-user storage key (mirrors chatPrefs). Anonymous users share a base key. */
export function themeStorageKey(userId: string | null): string {
  return userId ? `${THEME_STORAGE_PREFIX}:${userId}` : THEME_STORAGE_PREFIX
}

export function normalizeTheme(value: string | null | undefined): ThemeSetting | null {
  if (value === 'dark' || value === 'light' || value === 'system') {
    return value
  }
  return null
}

/** Read the stored theme setting, defaulting to `system`. */
export function readTheme(
  userId: string | null,
  storage: KVStorage | null = getBrowserStorage(),
): ThemeSetting {
  if (!storage) {
    return 'system'
  }
  try {
    return normalizeTheme(storage.getItem(themeStorageKey(userId))) ?? 'system'
  } catch {
    return 'system'
  }
}

/** Persist the theme setting. Errors must never break the app. */
export function writeTheme(
  userId: string | null,
  setting: ThemeSetting,
  storage: KVStorage | null = getBrowserStorage(),
): void {
  if (!storage) {
    return
  }
  try {
    storage.setItem(themeStorageKey(userId), setting)
  } catch {
    // Private mode or disabled storage must not break the theme switch.
  }
}

/** Resolve a setting to an actual theme, honouring the system preference. */
export function resolveTheme(setting: ThemeSetting, systemPrefersDark: boolean): ResolvedTheme {
  if (setting === 'dark') {
    return 'dark'
  }
  if (setting === 'light') {
    return 'light'
  }
  return systemPrefersDark ? 'dark' : 'light'
}

/** True when the OS requests a dark color scheme. */
export function readSystemPrefersDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches
  } catch {
    return false
  }
}

/**
 * Apply a theme setting to the document: sets `data-theme` on `<html>` and the
 * `color-scheme` so native controls match. Returns the resolved theme.
 */
export function applyTheme(
  setting: ThemeSetting,
  systemPrefersDark: boolean = readSystemPrefersDark(),
): ResolvedTheme {
  const resolved = resolveTheme(setting, systemPrefersDark)
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.setAttribute('data-theme', resolved)
    document.documentElement.style.colorScheme = resolved
  }
  return resolved
}