// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { ru } from './locales/ru'

/** Flatten a nested locale object into dotted leaf keys. */
function flatten(value: unknown, prefix = '', out: string[] = []): string[] {
  if (!value || typeof value !== 'object') {
    return out
  }
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (child && typeof child === 'object') {
      flatten(child, path, out)
    } else {
      out.push(path)
    }
  }
  return out
}

// Raw source of the app (Vite `?raw`), excluding the locale catalogs themselves.
const modules = import.meta.glob('../**/*.{ts,tsx}', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const sources = Object.entries(modules)
  .filter(([path]) => !path.includes('/i18n/locales/') && !path.endsWith('locales.usage.test.ts'))
  .map(([, text]) => text)
  .join('\n')

function isUsed(key: string): boolean {
  if ([`'${key}'`, `"${key}"`, '`' + key + '`'].some((q) => sources.includes(q))) {
    return true
  }
  // i18next generates plural forms from the base key.
  const plural = key.match(/^(.*)_(zero|one|two|few|many|other)$/)
  if (plural && isUsed(plural[1])) {
    return true
  }
  // Dynamic keys: `'prefix.' + value` / `` `prefix.${value}` `` /
  // camelCase suffix `` `prefix${value}` ``.
  const parent = key.includes('.') ? key.slice(0, key.lastIndexOf('.')) + '.' : key
  const stem = parent.endsWith('.') ? parent.slice(0, -1) : parent
  if (
    sources.includes(`'${parent}' +`) ||
    sources.includes(`"${parent}" +`) ||
    sources.includes('`' + parent + '${') ||
    // `labelKey = 'admin.settings.save' + capital(section)` then `t(labelKey)`.
    sources.includes(`'${stem}' +`)
  ) {
    return true
  }
  for (let index = key.length - 1; index >= 6; index -= 1) {
    const prefix = key.slice(0, index)
    if (
      sources.includes('`' + prefix + '${') ||
      // `'prefix' + capital(section)` composed prefixes.
      sources.includes(`'${prefix}' +`)
    ) {
      return true
    }
  }
  return false
}

describe('i18n catalog usage', () => {
  it('has no unused keys in the RU catalog', () => {
    const unused = flatten(ru).filter((key) => !isUsed(key))
    expect(unused).toEqual([])
  })
})
