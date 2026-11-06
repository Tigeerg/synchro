import type { Agent } from '../api/types'

/**
 * Roles a thematic chat may run: only the preset's declared defaults, in the
 * order the preset lists them. Foreign catalog roles are never offered — the
 * backend rejects them with 422.
 */
export function presetRoleOptions(
  defaultAgentKeys: string[],
  catalogAgents: Agent[],
): Agent[] {
  return defaultAgentKeys.flatMap((key) => {
    const agent = catalogAgents.find((item) => item.key === key)
    return agent ? [agent] : []
  })
}
