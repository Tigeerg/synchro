import type { UserPreset } from '../api/types'

const PREFIX = 'user:'

/**
 * A user preset is referenced in a conversation exactly like a built-in preset
 * key, but namespaced so it never collides with a server-defined key.
 * @example userPresetKey('f3c7...') -> 'user:f3c7...'
 */
export function userPresetKey(id: string): string {
  return `${PREFIX}${id}`
}

/** Whether a preset key references a user preset (`user:<uuid>`), not a built-in. */
export function isUserPresetKey(key: string | null | undefined): boolean {
  return typeof key === 'string' && key.startsWith(PREFIX) && key.length > PREFIX.length
}

/** The user-preset id stored inside a `user:<id>` key, or null when not a user key. */
export function userPresetIdFromKey(key: string | null | undefined): string | null {
  if (typeof key !== 'string' || !key.startsWith(PREFIX) || key.length <= PREFIX.length) {
    return null
  }
  return key.slice(PREFIX.length)
}

/** Resolve a `user:<id>` key to the matching user preset, if any. */
export function findUserPreset(
  userPresets: UserPreset[],
  key: string | null | undefined,
): UserPreset | undefined {
  const id = userPresetIdFromKey(key)
  if (!id) {
    return undefined
  }
  return userPresets.find((preset) => preset.id === id)
}

/** Human-friendly combined name for a preset key (built-in or user). */
export function resolvePresetName(
  presets: { key: string; name: string }[],
  userPresets: UserPreset[],
  key: string | null | undefined,
): string | null {
  if (!key) {
    return null
  }
  const builtin = presets.find((preset) => preset.key === key)
  if (builtin) {
    return builtin.name
  }
  return findUserPreset(userPresets, key)?.name ?? null
}

const OVERRIDES_LIMIT = 4000

/** True when a user preset draft is complete enough to be saved. */
export function isUserPresetDraftValid(name: string, overrideInstructions: string): boolean {
  return Boolean(name.trim()) && overrideInstructions.length <= OVERRIDES_LIMIT
}

/** Decode a stored role override (may be a JSON string or an object) into plain text. */
export function roleOverridesToText(value: unknown): string {
  if (typeof value === 'string') {
    return value
  }
  if (value && typeof value === 'object') {
    try {
      return JSON.stringify(value, null, 2)
    } catch {
      return ''
    }
  }
  return ''
}

/** Encode editor override text into the value sent to the server (free text). */
export function textToRoleOverrides(text: string): string | null {
  const trimmed = text.trim()
  return trimmed ? trimmed : null
}
