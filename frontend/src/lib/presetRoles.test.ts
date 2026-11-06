import { describe, expect, it } from 'vitest'
import type { Agent } from '../api/types'
import { presetRoleOptions } from './presetRoles'

function agent(key: string): Agent {
  return { key, name: key.toUpperCase(), description: '', model_tier: 'fast', skills: [] }
}

describe('presetRoleOptions', () => {
  const catalog = [agent('analyst'), agent('writer'), agent('coder'), agent('foreign')]

  it('lists only the preset roles, in the preset order', () => {
    const options = presetRoleOptions(['writer', 'analyst'], catalog)
    expect(options.map((item) => item.key)).toEqual(['writer', 'analyst'])
  })

  it('never offers a catalog role outside the preset defaults', () => {
    const options = presetRoleOptions(['analyst'], catalog)
    expect(options.map((item) => item.key)).not.toContain('foreign')
    expect(options).toHaveLength(1)
  })

  it('drops keys that are missing from the catalog', () => {
    expect(presetRoleOptions(['analyst', 'ghost'], catalog).map((item) => item.key)).toEqual([
      'analyst',
    ])
  })
})
