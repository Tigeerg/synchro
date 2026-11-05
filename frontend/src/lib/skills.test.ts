import { describe, expect, it } from 'vitest'
import type { Agent, Skill } from '../api/types'
import { resolveProjectSkills } from './skills'

const curator: Agent = {
  key: 'curator',
  name: 'Куратор',
  description: '',
  model_tier: 'reasoning',
  skills: ['search_history', 'get_current_time'],
}

const reviewer: Agent = {
  key: 'reviewer',
  name: 'Ревьюер',
  description: '',
  model_tier: 'analysis',
  skills: ['search_history'],
}

const skills: Skill[] = [
  {
    key: 'search_history',
    name: 'Поиск по истории',
    description: 'Найти сообщения',
    danger: 'safe',
    input_schema: { type: 'object' },
  },
]

describe('resolveProjectSkills', () => {
  it('deduplicates skills and collects agent names', () => {
    const resolved = resolveProjectSkills([curator, reviewer], skills)
    expect(resolved.map((item) => item.key)).toEqual(['search_history', 'get_current_time'])
    expect(resolved[0]?.agentNames).toEqual(['Куратор', 'Ревьюер'])
  })

  it('falls back to keys when the catalog is unavailable', () => {
    const resolved = resolveProjectSkills([curator], [])
    expect(resolved[1]).toMatchObject({
      key: 'get_current_time',
      name: 'get_current_time',
      danger: 'safe',
    })
  })
})
