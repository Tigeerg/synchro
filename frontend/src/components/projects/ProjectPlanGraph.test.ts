import { describe, expect, it } from 'vitest'
import { dependencyLayers } from './ProjectPlanGraph'

describe('dependencyLayers', () => {
  it('puts independent roots together and branches after their prerequisites', () => {
    const a = { id: 'a', dependencies: [] }
    const b = { id: 'b', dependencies: ['a'] }
    const c = { id: 'c', dependencies: ['a'] }
    const d = { id: 'd', dependencies: ['b', 'c'] }
    const independent = { id: 'independent', dependencies: [] }
    expect(dependencyLayers([d, c, independent, b, a])).toEqual({
      layers: [[independent, a], [c, b], [d]],
      unresolved: [],
    })
  })

  it('does not invent a layer for cycles or missing dependencies', () => {
    const cyclic = { id: 'a', dependencies: ['a'] }
    const missing = { id: 'b', dependencies: ['unknown'] }
    expect(dependencyLayers([cyclic, missing])).toEqual({
      layers: [], unresolved: [cyclic, missing],
    })
  })
})
