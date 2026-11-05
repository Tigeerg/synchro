import type { Agent, Skill, SkillDanger } from '../api/types'

export interface ResolvedSkill {
  key: string
  name: string
  description: string
  danger: SkillDanger
  agentNames: string[]
}

/**
 * Resolve the union of skills used by a project's roles, preserving the order in
 * which roles were added. Unknown skills fall back to their raw key so the UI stays
 * useful when the skills catalog is unavailable.
 */
export function resolveProjectSkills(agents: Agent[], catalog: Skill[]): ResolvedSkill[] {
  const byKey = new Map(catalog.map((skill) => [skill.key, skill]))
  const order: string[] = []
  const agentNames = new Map<string, string[]>()

  for (const agent of agents) {
    for (const key of agent.skills) {
      if (!agentNames.has(key)) {
        order.push(key)
        agentNames.set(key, [])
      }
      agentNames.get(key)?.push(agent.name)
    }
  }

  return order.map((key) => {
    const skill = byKey.get(key)
    return {
      key,
      name: skill?.name ?? key,
      description: skill?.description ?? '',
      danger: skill?.danger ?? 'safe',
      agentNames: agentNames.get(key) ?? [],
    }
  })
}
