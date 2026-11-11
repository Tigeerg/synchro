import { describe, expect, it } from 'vitest'
import type { ProjectUsageConversation } from '../api/types'
import {
  DEFAULT_USAGE_PERIOD_DAYS,
  MAX_USAGE_CONVERSATIONS,
  PROJECT_USAGE_PERIODS,
  sortConversationsByCost,
  topConversations,
} from './projectUsage'

function chat(
  conversation_id: string,
  title: string,
  cost_rub: number,
): ProjectUsageConversation {
  return {
    conversation_id,
    title,
    messages: 0,
    input_tokens: 0,
    output_tokens: 0,
    cost_rub,
  }
}

describe('projectUsage periods', () => {
  it('defaults to 30 days', () => {
    expect(DEFAULT_USAGE_PERIOD_DAYS).toBe(30)
  })

  it('offers 1, 7, 30, 90 day and all-time (0) options with catalog label keys', () => {
    expect(PROJECT_USAGE_PERIODS.map((option) => option.days)).toEqual([1, 7, 30, 90, 0])
    expect(PROJECT_USAGE_PERIODS.map((option) => option.labelKey)).toEqual([
      'project.days1',
      'project.period7',
      'project.period30',
      'project.period90',
      'usage.allTime',
    ])
  })

  it('maps the all-time option to days=0', () => {
    const allTime = PROJECT_USAGE_PERIODS.find((option) => option.labelKey === 'usage.allTime')
    expect(allTime?.days).toBe(0)
  })

  it('keeps the default period as one of the options', () => {
    expect(PROJECT_USAGE_PERIODS.some((option) => option.days === DEFAULT_USAGE_PERIOD_DAYS)).toBe(
      true,
    )
  })
})

describe('sortConversationsByCost', () => {
  it('sorts descending by cost', () => {
    const items = [
      chat('c1', 'Finance', 10),
      chat('c2', 'Travel', 40),
      chat('c3', 'Home', 20),
    ]
    expect(sortConversationsByCost(items).map((item) => item.conversation_id)).toEqual([
      'c2',
      'c3',
      'c1',
    ])
  })

  it('breaks cost ties by ascending title', () => {
    const items = [chat('c1', 'Zulu', 10), chat('c2', 'Alpha', 10), chat('c3', 'Mango', 10)]
    expect(sortConversationsByCost(items).map((item) => item.title)).toEqual([
      'Alpha',
      'Mango',
      'Zulu',
    ])
  })

  it('keeps the input list unchanged (non-mutating)', () => {
    const items = [chat('c1', 'B', 1), chat('c2', 'A', 2)]
    const copy = [...items]
    sortConversationsByCost(items)
    expect(items).toEqual(copy)
  })
})

describe('topConversations', () => {
  it('limits to the top 5 by default', () => {
    const items = Array.from({ length: 8 }, (_, index) => chat(`c${index}`, `Chat ${index}`, index))
    const top = topConversations(items)
    expect(top).toHaveLength(MAX_USAGE_CONVERSATIONS)
    expect(top[0]?.conversation_id).toBe('c7')
  })

  it('respects an explicit limit', () => {
    const items = [chat('c1', 'One', 10), chat('c2', 'Two', 20), chat('c3', 'Three', 30)]
    expect(topConversations(items, 2).map((item) => item.conversation_id)).toEqual(['c3', 'c2'])
  })

  it('returns all items when there are fewer than the limit', () => {
    const items = [chat('c1', 'One', 10)]
    expect(topConversations(items)).toHaveLength(1)
  })
})