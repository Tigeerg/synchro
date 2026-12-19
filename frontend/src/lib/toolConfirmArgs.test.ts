import { describe, expect, it } from 'vitest'
import i18n from '../i18n'
import { describeToolArguments, MAX_ARG_VALUE_CHARS } from './toolConfirmArgs'

const t = (key: string, options?: Record<string, unknown>): string =>
  String(i18n.t(key, options as never))

function rows(argumentsValue: Record<string, unknown> | null | undefined) {
  return describeToolArguments(argumentsValue, t)
}

describe('describeToolArguments', () => {
  it('maps known keys to readable labels and hides scaffolding flags', () => {
    const result = rows({
      path: 'docs/report.txt',
      operation: 'delete',
      sheet: 'Sheet1',
      cell_range: 'A1:B2',
      due_at: '2026-01-01',
      confirm: true,
      __internal: 'hidden',
    })
    expect(result.map((row) => row.key)).toEqual([
      'path',
      'operation',
      'sheet',
      'cell_range',
      'due_at',
    ])
    expect(result[0]).toMatchObject({
      label: i18n.t('chat.toolArgFile'),
      value: 'docs/report.txt',
    })
    expect(result[1]).toMatchObject({
      label: i18n.t('chat.toolArgOperation'),
      value: 'delete',
    })
    expect(result[2].label).toBe(i18n.t('chat.toolArgSheet'))
    expect(result[3].label).toBe(i18n.t('chat.toolArgRange'))
    expect(result[4].label).toBe(i18n.t('chat.toolArgDue'))
    expect(JSON.stringify(result)).not.toContain('confirm')
    expect(JSON.stringify(result)).not.toContain('hidden')
  })

  it('humanizes unknown keys and formats arrays, objects and primitives', () => {
    const result = rows({
      custom_field: 'value',
      tags: ['a', 'b'],
      ops: [{ op: 'set_cell', cell: 'A1' }],
      empty: [],
      count: 3,
      enabled: true,
      missing: null,
    })
    const byKey = Object.fromEntries(result.map((row) => [row.key, row]))
    expect(byKey.custom_field.label).toBe('Custom field')
    expect(byKey.custom_field.value).toBe('value')
    expect(byKey.tags.value).toBe('a, b')
    expect(byKey.ops.label).toBe(i18n.t('chat.toolArgChanges'))
    expect(byKey.ops.value).toContain('set_cell')
    expect(byKey.empty.value).toBe('—')
    expect(byKey.count.value).toBe('3')
    expect(byKey.enabled.value).toBe('true')
    expect(byKey.missing.value).toBe('—')
  })

  it('truncates long values and returns an empty list for empty arguments', () => {
    const long = 'x'.repeat(MAX_ARG_VALUE_CHARS + 100)
    const result = rows({ content: long })
    expect(result).toHaveLength(1)
    expect(result[0].value.endsWith('…')).toBe(true)
    expect(result[0].value.length).toBeLessThanOrEqual(MAX_ARG_VALUE_CHARS + 1)
    expect(result[0].value.startsWith('xxx')).toBe(true)
    expect(rows(null)).toEqual([])
    expect(rows(undefined)).toEqual([])
    expect(rows({})).toEqual([])
    expect(rows({ confirm: true, __x: 1 })).toEqual([])
  })
})
