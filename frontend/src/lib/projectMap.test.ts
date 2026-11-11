import { describe, expect, it } from 'vitest'
import type { Agent, ProjectDetail, Skill } from '../api/types'
import { buildProjectMap } from './projectMap'

const agents: Agent[] = [
  {
    key: 'engineer',
    name: 'Engineer',
    description: 'Builds things',
    model_tier: 'code',
    skills: ['code_edit', 'terminal'],
  },
  {
    key: 'researcher',
    name: 'Researcher',
    description: 'Finds facts',
    model_tier: 'analysis',
    skills: ['web_search'],
  },
]

const skills: Skill[] = [
  { key: 'code_edit', name: 'Edit code', description: '', danger: 'safe', input_schema: {} },
  { key: 'web_search', name: 'Web search', description: '', danger: 'safe', input_schema: {} },
]

function project(overrides: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    id: 'p1',
    name: 'Project',
    description: null,
    color: null,
    mode: 'files',
    preset_key: 'team',
    default_agent_key: 'engineer',
    agent_keys: ['engineer', 'researcher'],
    provider_profile_id: null,
    agent_models: {},
    conversation_count: 0,
    created_at: '',
    updated_at: '',
    preset: {
      key: 'team',
      name: 'Team',
      description: 'A team preset',
      default_agent_keys: ['engineer'],
    },
    agents: [],
    provider: null,
    ...overrides,
  }
}

describe('buildProjectMap', () => {
  it('builds preset, roles with models and skill names', () => {
    const map = buildProjectMap(
      project({ agent_models: { engineer: 'gpt-4' } }),
      agents,
      skills,
    )

    expect(map.hasContent).toBe(true)
    expect(map.preset).toEqual({
      key: 'team',
      name: 'Team',
      description: 'A team preset',
    })

    expect(map.roles).toHaveLength(2)
    expect(map.roles[0]).toMatchObject({
      key: 'engineer',
      name: 'Engineer',
      model: 'gpt-4',
      skills: [
        { key: 'code_edit', name: 'Edit code' },
        { key: 'terminal', name: 'terminal' },
      ],
    })
    expect(map.roles[1].model).toBeNull()
  })

  it('keeps role order from agent_keys and skips unknown roles', () => {
    const map = buildProjectMap(
      project({ agent_keys: ['engineer', 'missing', 'researcher'] }),
      agents,
      skills,
    )

    expect(map.roles.map((role) => role.key)).toEqual(['engineer', 'researcher'])
  })

  it('falls back to raw keys for unknown skills', () => {
    const map = buildProjectMap(
      project({ agent_keys: ['researcher'] }),
      agents,
      [],
    )

    expect(map.roles[0].skills).toEqual([{ key: 'web_search', name: 'web_search' }])
  })

  it('reports empty map with no preset and no roles', () => {
    const map = buildProjectMap(
      project({ preset_key: null, preset: null, agent_keys: [] }),
      agents,
      skills,
    )

    expect(map.hasContent).toBe(false)
    expect(map.preset).toBeNull()
    expect(map.roles).toEqual([])
  })

  it('still shows roles when there is no preset', () => {
    const map = buildProjectMap(
      project({ preset_key: null, preset: null, agent_keys: ['researcher'] }),
      agents,
      skills,
    )

    expect(map.hasContent).toBe(true)
    expect(map.preset).toBeNull()
    expect(map.roles).toHaveLength(1)
  })
})
