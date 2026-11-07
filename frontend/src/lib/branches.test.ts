import { describe, expect, it } from 'vitest'
import type { BranchRead, Message } from '../api/types'
import {
  branchMergeContent,
  branchSpoilerLabel,
  branchesByParentMap,
  groupBranchesByParent,
} from './branches'

function branch(overrides: Partial<BranchRead> = {}): BranchRead {
  return {
    id: 'b-1',
    conversation_id: 'c-1',
    parent_message_id: 'm-1',
    title: 'Deep dive',
    message_count: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: 'bm-1',
    conversation_id: 'c-1',
    sequence: 1,
    role: 'assistant' as const,
    content: 'Reply',
    model: 'm',
    input_tokens: 0,
    output_tokens: 0,
    cost_rub: 0,
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('groupBranchesByParent', () => {
  it('groups branches under their parent message', () => {
    const groups = groupBranchesByParent([
      branch({ id: 'b-1', parent_message_id: 'm1' }),
      branch({ id: 'b-2', parent_message_id: 'm1' }),
      branch({ id: 'b-3', parent_message_id: 'm2' }),
    ])
    expect(groups).toHaveLength(2)
    expect(groups[0].parentMessageId).toBe('m1')
    expect(groups[1].parentMessageId).toBe('m2')
    expect(groups[0].branches.map((item) => item.id)).toEqual(['b-1', 'b-2'])
    expect(groups[1].branches.map((item) => item.id)).toEqual(['b-3'])
  })

  it('branchesByParentMap maps parent id to branches for render lookups', () => {
    const map = branchesByParentMap([
      branch({ id: 'b-1', parent_message_id: 'm1' }),
      branch({ id: 'b-2', parent_message_id: 'm1' }),
    ])
    expect(map.get('m1')?.map((item) => item.id)).toEqual(['b-1', 'b-2'])
    expect(map.get('m2')).toBeUndefined()
  })
})

describe('branchSpoilerLabel', () => {
  it('combines the title and the message count', () => {
    expect(branchSpoilerLabel('Branch', 3)).toBe('Branch · 3')
  })
})

describe('branchMergeContent', () => {
  it('returns the last assistant reply when present', () => {
    const content = branchMergeContent([
      message({ id: 'a', role: 'assistant', content: 'First answer' }),
      message({ id: 'u', role: 'user', content: 'Question' }),
      message({ id: 'b', role: 'assistant', content: 'Final answer' }),
    ])
    expect(content).toBe('Final answer')
  })

  it('falls back to the last message when there is no assistant reply', () => {
    const content = branchMergeContent([
      message({ id: 'u1', role: 'user', content: 'First' }),
      message({ id: 'u2', role: 'user', content: 'Second' }),
    ])
    expect(content).toBe('Second')
  })

  it('returns an empty string for an empty branch', () => {
    expect(branchMergeContent([])).toBe('')
  })
})
