import type { ProjectUsageConversation } from '../api/types'
import { sortByCostDesc } from './analytics'

/** Period options for the project usage block, each mapped to a catalog label key. */
export const PROJECT_USAGE_PERIODS: readonly { days: number; labelKey: string }[] = [
  { days: 1, labelKey: 'project.days1' },
  { days: 7, labelKey: 'project.period7' },
  { days: 30, labelKey: 'project.period30' },
  { days: 90, labelKey: 'project.period90' },
  // `days: 0` means "all time" (no lower time bound) on the backend.
  { days: 0, labelKey: 'usage.allTime' },
]

export const DEFAULT_USAGE_PERIOD_DAYS = 30
/** How many chats are shown before the "more" toggle. */
export const MAX_USAGE_CONVERSATIONS = 5

/** Conversations ordered by spend: descending cost, then ascending title. */
export function sortConversationsByCost(
  items: readonly ProjectUsageConversation[],
): ProjectUsageConversation[] {
  return sortByCostDesc(items, (chat) => chat.cost_rub, (chat) => chat.title)
}

/** Top conversations by spend, limited to `limit` (default 5). */
export function topConversations(
  items: readonly ProjectUsageConversation[],
  limit = MAX_USAGE_CONVERSATIONS,
): ProjectUsageConversation[] {
  return sortConversationsByCost(items).slice(0, limit)
}