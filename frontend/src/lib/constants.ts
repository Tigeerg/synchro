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

export const MAX_MESSAGE_LENGTH = 100_000
export const MAX_SUMMARY_LENGTH = 20_000

export const FLOW_CONVERSATION_STORAGE_KEY = 'synchro.flowConversationId'
