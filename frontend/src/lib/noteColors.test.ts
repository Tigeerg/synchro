// @vitest-environment node
import { describe, expect, it } from 'vitest'
import {
  NOTE_COLOR_KEYS,
  normalizeNoteColor,
  noteCardClass,
  noteSwatchClass,
} from './noteColors'

describe('noteColors', () => {
  it('maps canonical keys to non-empty theme-aware classes', () => {
    for (const key of NOTE_COLOR_KEYS) {
      expect(noteCardClass(key)).toMatch(/bg-/)
      expect(noteSwatchClass(key)).toMatch(/bg-/)
    }
  })

  it('normalizes legacy CSS names and pastel hexes', () => {
    expect(normalizeNoteColor('yellow')).toBe('yellow')
    expect(normalizeNoteColor('green')).toBe('green')
    expect(normalizeNoteColor('red')).toBe('pink')
    expect(normalizeNoteColor('#fff8b8')).toBe('yellow')
    expect(normalizeNoteColor('#e8d3f5')).toBe('purple')
  })

  it('returns null/empty for unknown or missing colours', () => {
    expect(normalizeNoteColor(null)).toBeNull()
    expect(normalizeNoteColor('magenta')).toBeNull()
    expect(noteCardClass(null)).toBe('')
    expect(noteCardClass('magenta')).toBe('')
  })
})