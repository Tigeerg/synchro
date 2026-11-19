/**
 * Note colour system (Google-Keep style).
 *
 * Earlier builds stored raw CSS colour names ("yellow"/"green"/"red") or light
 * pastel hexes, which rendered as garish backgrounds and broke text contrast on
 * the dark theme. We now store short canonical keys and render them as subtle,
 * theme-aware tints (low-opacity background + matching border), so a note reads
 * the same in light and dark mode. Legacy values are still mapped for old rows.
 */

export type NoteColorKey = 'yellow' | 'green' | 'blue' | 'pink' | 'purple' | 'orange'

export const NOTE_COLOR_KEYS: NoteColorKey[] = [
  'yellow',
  'green',
  'blue',
  'pink',
  'purple',
  'orange',
]

const CARD_CLASSES: Record<NoteColorKey, string> = {
  yellow: 'border-amber-400/30 bg-amber-400/[0.07]',
  green: 'border-emerald-400/30 bg-emerald-400/[0.07]',
  blue: 'border-sky-400/30 bg-sky-400/[0.07]',
  pink: 'border-pink-400/30 bg-pink-400/[0.07]',
  purple: 'border-violet-400/30 bg-violet-400/[0.07]',
  orange: 'border-orange-400/30 bg-orange-400/[0.07]',
}

const SWATCH_CLASSES: Record<NoteColorKey, string> = {
  yellow: 'bg-amber-400',
  green: 'bg-emerald-400',
  blue: 'bg-sky-400',
  pink: 'bg-pink-400',
  purple: 'bg-violet-400',
  orange: 'bg-orange-400',
}

/** Legacy stored values → canonical key (covers CSS names and old pastel hexes). */
const LEGACY: Record<string, NoteColorKey> = {
  yellow: 'yellow',
  green: 'green',
  blue: 'blue',
  red: 'pink',
  orange: 'orange',
  purple: 'purple',
  pink: 'pink',
  '#fff8b8': 'yellow',
  '#d7f5d3': 'green',
  '#d3ecf5': 'blue',
  '#f5d3e8': 'pink',
  '#e8d3f5': 'purple',
  '#f5ddd3': 'orange',
}

function isKey(value: string): value is NoteColorKey {
  return (NOTE_COLOR_KEYS as string[]).includes(value)
}

/** Resolve any stored colour value to a canonical key (or null). */
export function normalizeNoteColor(color: string | null | undefined): NoteColorKey | null {
  if (!color) {
    return null
  }
  const value = color.trim().toLowerCase()
  if (isKey(value)) {
    return value
  }
  return LEGACY[value] ?? null
}

/** Card classes (border + tinted background) for a stored colour value. */
export function noteCardClass(color: string | null | undefined): string {
  const key = normalizeNoteColor(color)
  return key ? CARD_CLASSES[key] : ''
}

/** Solid swatch class for the colour picker. */
export function noteSwatchClass(key: NoteColorKey): string {
  return SWATCH_CLASSES[key]
}