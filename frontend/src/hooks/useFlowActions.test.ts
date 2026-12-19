// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Conversation } from '../api/types'
import { useFlowActions } from './useFlowActions'

const conversation: Conversation = {
  id: 'flow-1',
  title: 'Flow',
  mode: 'flow',
  model: 'gpt-oss-20b',
  system_prompt: null,
  summary: null,
  pinned: false,
  archived: false,
  tags: [],
  message_count: 2,
  project_id: null,
  agent_key: null,
  preset_key: null,
  project_name: null,
  provider_profile_id: null,
  style: null,
  image_model: null,
  research_mode: false,
  plan_mode: false,
  critic_mode: false,
  created_at: '',
  updated_at: '',
}

function setup() {
  return renderHook(() =>
    useFlowActions({
      conversation,
      apply: vi.fn(),
      resetStream: vi.fn(),
      reloadConversation: vi.fn(async () => {}),
      reloadMessages: vi.fn(async () => {}),
    }),
  )
}

describe('useFlowActions promote', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('openPromote stores the provided message id and opens the dialog', () => {
    const { result } = setup()
    act(() => result.current.openPromote('msg-7'))
    expect(result.current.promoteOpen).toBe(true)
    expect(result.current.promoteMessageId).toBe('msg-7')
  })

  it('openPromote without an id keeps the message id null (last exchange)', () => {
    const { result } = setup()
    act(() => result.current.openPromote('msg-7'))
    act(() => result.current.openPromote())
    expect(result.current.promoteOpen).toBe(true)
    expect(result.current.promoteMessageId).toBeNull()
  })
})