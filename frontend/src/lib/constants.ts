export const APP_NAME = 'Synchro'

export const CHAT_SUGGESTION_KEYS = [
  'chat.suggestionDocker',
  'chat.suggestionPlan',
  'chat.suggestionEmail',
] as const

export const TAG_COLORS: readonly string[] = [
  '#22d3ee',
  '#34d399',
  '#60a5fa',
  '#a78bfa',
  '#f472b6',
  '#f59e0b',
  '#ef4444',
  '#94a3b8',
]

export interface ProjectColorOption {
  value: string
  nameKey: string
}

/** Soft accent colors for projects, readable on the dark theme. `nameKey` is a
 * catalog key (the `colors.*` block) used for the accessible label. */
export const PROJECT_COLORS: readonly ProjectColorOption[] = [
  { value: '#5eead4', nameKey: 'colors.mint' },
  { value: '#34d399', nameKey: 'colors.emerald' },
  { value: '#2dd4bf', nameKey: 'colors.teal' },
  { value: '#22d3ee', nameKey: 'colors.cyan' },
  { value: '#38bdf8', nameKey: 'colors.sky' },
  { value: '#60a5fa', nameKey: 'colors.blue' },
  { value: '#818cf8', nameKey: 'colors.indigo' },
  { value: '#a78bfa', nameKey: 'colors.violet' },
  { value: '#e879f9', nameKey: 'colors.fuchsia' },
  { value: '#fb7185', nameKey: 'colors.rose' },
  { value: '#fbbf24', nameKey: 'colors.amber' },
  { value: '#fb923c', nameKey: 'colors.orange' },
]

export const MAX_MESSAGE_LENGTH = 100_000
export const MAX_SUMMARY_LENGTH = 20_000
export const MAX_PROJECT_INSTRUCTIONS = 8_000

export const FLOW_CONVERSATION_STORAGE_KEY = 'synchro.flowConversationId'
