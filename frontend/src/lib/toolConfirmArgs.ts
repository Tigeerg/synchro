import type { ToolRememberScope } from '../api/types'

/** Default TTL shown in the confirmation card (mirrors the backend default 30). */
export const DEFAULT_CONFIRM_TEMP_ALLOW_MINUTES = 30
/** Maximum characters shown for one argument value before an ellipsis. */
export const MAX_ARG_VALUE_CHARS = 180

export type ToolArgsTranslate = (key: string, options?: Record<string, unknown>) => string

export interface ToolArgumentRow {
  key: string
  label: string
  value: string
}

// Known argument keys -> i18n suffix under `chat.toolArg*`. Unknown keys fall
// back to a humanized key name. Keep this list small and product-oriented.
const LABEL_KEYS: Record<string, string> = {
  file: 'toolArgFile',
  path: 'toolArgFile',
  file_path: 'toolArgFile',
  filename: 'toolArgFile',
  name: 'toolArgName',
  folder: 'toolArgFolder',
  target_folder: 'toolArgFolder',
  project_folder: 'toolArgFolder',
  url: 'toolArgUrl',
  query: 'toolArgQuery',
  queries: 'toolArgQuery',
  sheet: 'toolArgSheet',
  cell_range: 'toolArgRange',
  range: 'toolArgRange',
  operation: 'toolArgOperation',
  action: 'toolArgOperation',
  ops: 'toolArgChanges',
  prompt: 'toolArgDescription',
  description: 'toolArgDescription',
  title: 'toolArgTitle',
  command: 'toolArgCommand',
  content: 'toolArgText',
  body: 'toolArgText',
  text: 'toolArgText',
  due_note: 'toolArgDue',
  due_at: 'toolArgDue',
  due: 'toolArgDue',
  status: 'toolArgStatus',
  amount: 'toolArgValue',
  value: 'toolArgValue',
  project: 'toolArgProject',
  project_id: 'toolArgProject',
  size: 'toolArgSize',
  model: 'toolArgModel',
  priority: 'toolArgPriority',
  tags: 'toolArgTags',
  list_id: 'toolArgList',
  source: 'toolArgSource',
  target: 'toolArgTarget',
  old_string: 'toolArgBefore',
  old_text: 'toolArgBefore',
  old: 'toolArgBefore',
  new_string: 'toolArgAfter',
  new_text: 'toolArgAfter',
  new: 'toolArgAfter',
}

export function isHiddenArgumentKey(key: string): boolean {
  return key === 'confirm' || key.startsWith('__')
}

function humanizeKey(key: string): string {
  const spaced = key
    .replace(/[_-]+/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase()
  if (!spaced) {
    return key
  }
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

function truncateValue(value: string): string {
  if (value.length <= MAX_ARG_VALUE_CHARS) {
    return value
  }
  return `${value.slice(0, MAX_ARG_VALUE_CHARS - 1).trimEnd()}…`
}

function compactJson(value: unknown): string {
  try {
    return truncateValue(JSON.stringify(value))
  } catch {
    return truncateValue(String(value))
  }
}

function formatValue(raw: unknown): string {
  if (raw === null || raw === undefined) {
    return '—'
  }
  if (typeof raw === 'string') {
    return truncateValue(raw)
  }
  if (typeof raw === 'number' || typeof raw === 'boolean' || typeof raw === 'bigint') {
    return String(raw)
  }
  if (Array.isArray(raw)) {
    if (raw.length === 0) {
      return '—'
    }
    const primitive = raw.every(
      (item) =>
        typeof item === 'string' ||
        typeof item === 'number' ||
        typeof item === 'boolean' ||
        typeof item === 'bigint',
    )
    if (primitive) {
      return truncateValue(raw.map((item) => String(item)).join(', '))
    }
    return compactJson(raw)
  }
  if (typeof raw === 'object') {
    return compactJson(raw)
  }
  return truncateValue(String(raw))
}

export function describeToolArguments(
  argumentsValue: Record<string, unknown> | null | undefined,
  t: ToolArgsTranslate,
): ToolArgumentRow[] {
  if (!argumentsValue) {
    return []
  }
  return Object.entries(argumentsValue)
    .filter(([key]) => !isHiddenArgumentKey(key))
    .map(([key, raw]) => {
      const labelKey = LABEL_KEYS[key]
      const label = labelKey ? t(`chat.${labelKey}`) : humanizeKey(key)
      return { key, label, value: formatValue(raw) }
    })
}

export function isRememberScope(value: unknown): value is ToolRememberScope {
  return value === 'project' || value === 'conversation' || value === 'turn'
}
