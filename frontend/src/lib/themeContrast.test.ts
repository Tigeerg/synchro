import { describe, expect, it } from 'vitest'
import {
  contrastRatio,
  DARK_THEME,
  LIGHT_THEME,
  relativeLuminance,
  WCAG_AA_LARGE_UI,
  WCAG_AA_NORMAL,
} from './themeContrast'

describe('contrastRatio', () => {
  it('returns 21 for black on white', () => {
    expect(contrastRatio('#ffffff', '#000000')).toBe(21)
    expect(contrastRatio('#000000', '#ffffff')).toBe(21)
  })

  it('returns 1 for identical colors', () => {
    expect(contrastRatio('#0b1118', '#0b1118')).toBe(1)
  })

  it('accepts 3-digit and bare hex', () => {
    expect(contrastRatio('fff', '000')).toBe(21)
  })

  it('rejects malformed input', () => {
    expect(() => contrastRatio('#12345', '#000000')).toThrow()
    expect(() => relativeLuminance('nope')).toThrow()
  })
})

describe('dark-theme tokens (WCAG AA)', () => {
  it('body text on the app background is AA normal', () => {
    expect(contrastRatio(DARK_THEME.text, DARK_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
    expect(contrastRatio(DARK_THEME.text, DARK_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
  })

  it('muted text on surfaces is AA normal', () => {
    expect(contrastRatio(DARK_THEME.textMuted, DARK_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
    expect(contrastRatio(DARK_THEME.textMuted, DARK_THEME.surfaceMuted)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
  })

  it('interactive accents meet the AA large/UI floor', () => {
    expect(contrastRatio(DARK_THEME.accent, DARK_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
    expect(contrastRatio(DARK_THEME.danger, DARK_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
    expect(contrastRatio(DARK_THEME.accent, DARK_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
  })

  it('keeps borders visibly distinct from their background', () => {
    // Faint borders on near-black cannot reach 3:1 (WCAG 1.4.11); we assert they
    // stay a clear step above the flat background so elements do not disappear.
    expect(contrastRatio(DARK_THEME.border, DARK_THEME.bg)).toBeGreaterThanOrEqual(1.3)
    expect(contrastRatio(DARK_THEME.border, DARK_THEME.surface)).toBeGreaterThanOrEqual(1.3)
  })
})

describe('light-theme tokens (WCAG AA)', () => {
  it('body text on the app background is AA normal', () => {
    expect(contrastRatio(LIGHT_THEME.text, LIGHT_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
    expect(contrastRatio(LIGHT_THEME.text, LIGHT_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
  })

  it('muted text on surfaces is AA normal', () => {
    expect(contrastRatio(LIGHT_THEME.textMuted, LIGHT_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
    expect(contrastRatio(LIGHT_THEME.textMuted, LIGHT_THEME.surfaceMuted)).toBeGreaterThanOrEqual(
      WCAG_AA_NORMAL,
    )
  })

  it('interactive accents meet the AA large/UI floor', () => {
    expect(contrastRatio(LIGHT_THEME.accent, LIGHT_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
    expect(contrastRatio(LIGHT_THEME.danger, LIGHT_THEME.bg)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
    expect(contrastRatio(LIGHT_THEME.accent, LIGHT_THEME.surface)).toBeGreaterThanOrEqual(
      WCAG_AA_LARGE_UI,
    )
  })

  it('keeps light borders a visible step above the background', () => {
    // Pastel-gray borders sit below 3:1 by design (design-system.md §3.1 records
    // decorative borders may be softer); assert they still read as a clear rule.
    expect(contrastRatio(LIGHT_THEME.border, LIGHT_THEME.bg)).toBeGreaterThanOrEqual(1.2)
    expect(contrastRatio(LIGHT_THEME.border, LIGHT_THEME.surface)).toBeGreaterThanOrEqual(1.2)
  })
})