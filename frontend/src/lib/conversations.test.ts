import { describe, expect, it } from 'vitest'
import type { Conversation, Preset } from '../api/types'
import { conversationOrigin, findPreset } from './conversations'

const presets: Preset[] = [
  {
    key: 'finance',
    name: 'Personal finance',
    description: 'Budgets and spending',
    default_agent_keys: ['analyst', 'advisor'],
  },
]

function makeConversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'conversation-1',
    title: 'Chat',
    mode: 'standard',
    model: 'mock',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 0,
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
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('findPreset', () => {
  it('finds a preset by key', () => {
    expect(findPreset(presets, 'finance')?.name).toBe('Personal finance')
  })

  it('returns undefined for an empty or unknown key', () => {
    expect(findPreset(presets, null)).toBeUndefined()
    expect(findPreset(presets, 'unknown')).toBeUndefined()
  })
})

describe('conversationOrigin', () => {
  it('labels a project chat with the project name', () => {
    expect(
      conversationOrigin(
        makeConversation({
          project_id: 'project-1',
          project_name: 'Work',
          preset_key: null,
        }),
        presets,
      ),
    ).toEqual({ kind: 'project', label: 'Work' })
  })

  it('prefers the project even if a preset key is present', () => {
    expect(
      conversationOrigin(
        makeConversation({
          project_id: 'project-1',
          project_name: 'Work',
          preset_key: 'finance',
        }),
        presets,
      ),
    ).toEqual({ kind: 'project', label: 'Work' })
  })

  it('labels a standalone thematic chat with the preset name', () => {
    expect(
      conversationOrigin(makeConversation({ preset_key: 'finance' }), presets),
    ).toEqual({ kind: 'preset', label: 'Personal finance' })
  })

  it('falls back to the preset key when the catalog entry is missing', () => {
    expect(
      conversationOrigin(makeConversation({ preset_key: 'retired_preset' }), presets),
    ).toEqual({ kind: 'preset', label: 'retired_preset' })
  })

  it('returns null for an ordinary chat and a project without a name', () => {
    expect(conversationOrigin(makeConversation(), presets)).toBeNull()
    expect(
      conversationOrigin(makeConversation({ project_id: 'project-1' }), presets),
    ).toBeNull()
  })
})
