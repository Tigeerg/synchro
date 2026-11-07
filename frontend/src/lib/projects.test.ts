import { describe, expect, it } from 'vitest'
import type { Agent, Preset } from '../api/types'
import { agentName, findAgent, presetAgentSelection } from './projects'
import { PROJECT_COLORS } from './constants'

const preset: Preset = {
  key: 'personal_assistant',
  name: 'Assistant',
  description: 'Plans and reminders',
  instructions: '',
  default_agent_keys: ['curator', 'secretary', 'curator'],
}

describe('presetAgentSelection', () => {
  it('keeps catalog order, removes duplicates and picks the first default', () => {
    expect(presetAgentSelection(preset)).toEqual({
      agentKeys: ['curator', 'secretary'],
      defaultAgentKey: 'curator',
    })
  })

  it('returns an empty selection when the preset is missing', () => {
    expect(presetAgentSelection(null)).toEqual({ agentKeys: [], defaultAgentKey: '' })
  })
})

describe('agent lookup', () => {
  const agents: Agent[] = [
    { key: 'curator', name: 'Curator', description: '', model_tier: 'reasoning', skills: [] },
    { key: 'secretary', name: 'Secretary', description: '', model_tier: 'fast', skills: [] },
  ]

  it('finds an agent by key', () => {
    expect(findAgent(agents, 'secretary')?.name).toBe('Secretary')
  })

  it('falls back to the key when the catalog entry is missing', () => {
    expect(agentName(agents, 'reviewer')).toBe('reviewer')
    expect(agentName(agents, null)).toBe('')
  })
})

describe('PROJECT_COLORS', () => {
  it('exposes unique #rrggbb hex values with catalog name keys', () => {
    const values = PROJECT_COLORS.map((option) => option.value)
    expect(new Set(values).size).toBe(PROJECT_COLORS.length)
    for (const option of PROJECT_COLORS) {
      expect(option.value).toMatch(/^#[0-9a-f]{6}$/i)
      expect(option.nameKey).toMatch(/^colors\.[a-z]+$/)
    }
  })
})
