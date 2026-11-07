/**
 * Theme contrast helpers (WCAG 2.x relative luminance).
 * Kept pure and dependency-free so the theme can be validated by tests.
 */

export interface DarkThemeToken {
  /** App background, deepest surface. ink-950 #05080b. */
  bg: string
  /** Cards, inputs, panels. ink-900. */
  surface: string
  /** Secondary blocks, selects. ink-850. */
  surfaceMuted: string
  /** Primary text. slate-100. */
  text: string
  /** Secondary/helper text. slate-400. */
  textMuted: string
  /** Interactive accent (focus rings, active tabs). accent cyan #22d3ee. */
  accent: string
  /** Destructive/error. red-400. */
  danger: string
  /** Border color: white/0.14 blended over the ink-950 background. */
  border: string
}

/**
 * Dark-theme color tokens with the hex values that the UI actually uses after
 * the contrast pass. Border is the WCAG-visible blend of `white @ 0.14` over
 * the `bg` background. Keep this in sync with tailwind.config.ts / index.css.
 */
export const DARK_THEME: DarkThemeToken = {
  bg: '#05080b',
  surface: '#0b1118',
  surfaceMuted: '#0f1720',
  text: '#e2e8f0',
  textMuted: '#94a3b8',
  accent: '#22d3ee',
  danger: '#f87171',
  border: '#2c3138',
}

export interface LightThemeToken {
  bg: string
  surface: string
  surfaceMuted: string
  text: string
  textMuted: string
  accent: string
  danger: string
  border: string
}

/**
 * Light-theme tokens from design-system.md §3 (pastel-gray palette). Accent is
 * the deeper cyan so links and icons keep a strong 3:1 contrast on white.
 */
export const LIGHT_THEME: LightThemeToken = {
  bg: '#f6f7f8',
  surface: '#ffffff',
  surfaceMuted: '#eef0f2',
  text: '#1f2933',
  textMuted: '#5b6570',
  accent: '#0891b2',
  danger: '#b91c1c',
  border: '#d9dde2',
}

/** WCAG minimums. */
export const WCAG_AA_NORMAL = 4.5
export const WCAG_AA_LARGE_UI = 3

const HEX_RE = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i

function parseHex(hex: string): number[] {
  const raw = hex.trim()
  if (!HEX_RE.test(raw)) {
    throw new Error(`Invalid hex color: ${hex}`)
  }
  const body = raw.replace('#', '')
  const full = body.length === 3
    ? body.split('').map((c) => c + c).join('')
    : body
  const int = parseInt(full, 16)
  // eslint-disable-next-line no-bitwise
  return [(int >> 16) & 0xff, (int >> 8) & 0xff, int & 0xff]
}

function channelLuminance(c: number): number {
  const s = c / 255
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
}

/** Relative luminance in [0, 1] (WCAG 2.x). */
export function relativeLuminance(hex: string): number {
  const [r, g, b] = parseHex(hex)
  return 0.2126 * channelLuminance(r) + 0.7152 * channelLuminance(g) + 0.0722 * channelLuminance(b)
}

/**
 * WCAG contrast ratio between two hex colors (1..21).
 * Validates that the foreground token has an acceptable contrast floor.
 */
export function contrastRatio(hexA: string, hexB: string): number {
  const la = relativeLuminance(hexA)
  const lb = relativeLuminance(hexB)
  const [light, dark] = la >= lb ? [la, lb] : [lb, la]
  const ratio = (light + 0.05) / (dark + 0.05)
  return Math.round(ratio * 100) / 100
}