import { describe, expect, it } from 'vitest'
import { en } from './en'
import { ru } from './ru'

function flattenCatalog(
  value: unknown,
  prefix = '',
  output = new Map<string, string>(),
): Map<string, string> {
  if (typeof value === 'string') {
    output.set(prefix, value)
    return output
  }
  if (typeof value === 'object' && value !== null) {
    for (const [key, child] of Object.entries(value)) {
      flattenCatalog(child, prefix ? `${prefix}.${key}` : key, output)
    }
  }
  return output
}

describe('translation catalogs', () => {
  const ruValues = flattenCatalog(ru)
  const enValues = flattenCatalog(en)

  it('has exactly the same key set in ru and en', () => {
    const ruKeys = Array.from(ruValues.keys()).sort()
    const enKeys = Array.from(enValues.keys()).sort()
    expect(enKeys).toEqual(ruKeys)
  })

  it('has no empty translation values', () => {
    for (const [catalogName, values] of [
      ['ru', ruValues],
      ['en', enValues],
    ] as const) {
      for (const [key, value] of values) {
        expect(value.trim(), `${catalogName}.${key} must not be empty`).not.toBe('')
      }
    }
  })

  it('uses the same interpolation placeholders in both languages', () => {
    const placeholderPattern = /\{\{\s*([\w.]+)\s*\}\}/g
    const placeholders = (value: string): string[] =>
      Array.from(value.matchAll(placeholderPattern), (match) => match[1] ?? '').sort()

    for (const [key, ruValue] of ruValues) {
      const enValue = enValues.get(key)
      expect(enValue, `en.${key} is missing`).toBeDefined()
      expect(placeholders(enValue ?? '')).toEqual(placeholders(ruValue))
    }
  })
})
