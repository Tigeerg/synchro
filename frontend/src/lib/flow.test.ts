import { describe, expect, it } from 'vitest'
import type { Agent, ProjectDetail } from '../api/types'
import { defaultPromoteAgentKey, isPromoteReady } from './flow'

const curator: Agent = {
  key: 'curator',
  name: 'Curator',
  description: '',
  model_tier: 'reasoning',
  skills: [],
}
const secretary: Agent = {
  key: 'secretary',
  name: 'Secretary',
  description: '',
  model_tier: 'fast',
  skills: [],
}

function project(overrides: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    id: 'project-1',
    name: 'Project',
    description: null,
    color: null,
    mode: 'files',
    preset_key: 'personal_assistant',
    default_agent_key: 'curator',
    agent_keys: ['curator', 'secretary'],
    provider_profile_id: null,
    conversation_count: 0,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    preset: {
      key: 'personal_assistant',
      name: 'Assistant',
      description: '',
      instructions: '',
      default_agent_keys: ['curator'],
    },
    agents: [curator, secretary],
    provider: null,
    ...overrides,
  }
}

describe('defaultPromoteAgentKey', () => {
  it('uses the project default role', () => {
    expect(defaultPromoteAgentKey(project())).toBe('curator')
  })

  it('falls back to the first role when the default is no longer available', () => {
    expect(
      defaultPromoteAgentKey(project({ default_agent_key: 'reviewer' })),
    ).toBe('curator')
  })

  it('returns an empty role for a project without roles', () => {
    expect(defaultPromoteAgentKey(project({ agents: [], agent_keys: [] }))).toBe('')
  })

  it('returns an empty role without a project', () => {
    expect(defaultPromoteAgentKey(null)).toBe('')
  })
})

describe('isPromoteReady', () => {
  it('requires a target project to promote', () => {
    expect(isPromoteReady('project-1')).toBe(true)
    expect(isPromoteReady('')).toBe(false)
  })

  it('does not require a role: projects without roles promote without one', () => {
    expect(isPromoteReady('project-1')).toBe(true)
  })
})
