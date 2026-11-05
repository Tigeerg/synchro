import { readdirSync, readFileSync, statSync } from 'node:fs'
import { extname, join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { ru } from './locales/ru'

function flattenCatalog(
  value: unknown,
  prefix = '',
  output = new Set<string>(),
): Set<string> {
  if (typeof value === 'string') {
    output.add(prefix)
    return output
  }
  if (typeof value === 'object' && value !== null) {
    for (const [key, child] of Object.entries(value)) {
      flattenCatalog(child, prefix ? `${prefix}.${key}` : key, output)
    }
  }
  return output
}

function collectSourceFiles(directory: string): string[] {
  const files: string[] = []
  for (const entry of readdirSync(directory)) {
    const fullPath = join(directory, entry)
    if (statSync(fullPath).isDirectory()) {
      if (entry === 'locales') {
        continue
      }
      files.push(...collectSourceFiles(fullPath))
      continue
    }
    if (['.ts', '.tsx'].includes(extname(entry)) && !entry.endsWith('.test.ts') && !entry.endsWith('.test.tsx')) {
      files.push(fullPath)
    }
  }
  return files
}

describe('translation key usage', () => {
  const catalogKeys = flattenCatalog(ru)
  const sourceRoot = resolve(process.cwd(), 'src')
  const literalKeyPattern = /\b(?:i18n\.)?t\(\s*['"]([^'"]+)['"]/g
  const pluralSuffixes = ['_one', '_few', '_many', '_other'] as const

  function hasCatalogKey(key: string): boolean {
    return catalogKeys.has(key) || pluralSuffixes.some((suffix) => catalogKeys.has(`${key}${suffix}`))
  }

  it('only uses literal keys that exist in the catalog', () => {
    const missing: string[] = []

    for (const file of collectSourceFiles(sourceRoot)) {
      const source = readFileSync(file, 'utf8')
      for (const match of source.matchAll(literalKeyPattern)) {
        const key = match[1]
        if (key && !hasCatalogKey(key)) {
          missing.push(`${relative(sourceRoot, file)}: ${key}`)
        }
      }
    }

    expect(missing).toEqual([])
  })
})
