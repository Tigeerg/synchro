import type { Agent, ProjectDetail, Skill } from '../api/types'
import type { AgentModels } from './projectModels'

/** One skill chip on a role card. Unknown skills keep their raw key as the name. */
export interface ProjectMapSkill {
  key: string
  name: string
}

/** A resolved role card for the project map. */
export interface ProjectMapRole {
  key: string
  name: string
  description: string
  /** Explicit per-role model override, or null when the role uses the project default. */
  model: string | null
  skills: ProjectMapSkill[]
}

/** The preset block shown at the top of the map. */
export interface ProjectMapPreset {
  key: string
  name: string
  description: string
}

/** The read-only visual model of a project: a preset and its roles with skills. */
export interface ProjectMapModel {
  preset: ProjectMapPreset | null
  roles: ProjectMapRole[]
  /** True when there is something meaningful to draw (preset or any role). */
  hasContent: boolean
}

/**
 * Build the project map model from the project detail plus the role/skill
 * catalogs. Roles come from `project.agent_keys` (order preserved); each role's
 * model is `project.agent_models[key]` when set, otherwise null (the role uses
 * the project default). Skill keys are resolved to names via the catalog, and
 * unknown keys fall back to the raw key so the map stays useful offline.
 */
export function buildProjectMap(
  project: ProjectDetail,
  agents: Agent[],
  skills: Skill[],
): ProjectMapModel {
  const agentByKey = new Map(agents.map((agent) => [agent.key, agent]))
  const skillByKey = new Map(skills.map((skill) => [skill.key, skill]))
  const agentModels: AgentModels = project.agent_models ?? {}

  const roles: ProjectMapRole[] = []
  for (const key of project.agent_keys) {
    const agent = agentByKey.get(key)
    if (!agent) {
      continue
    }
    const model = agentModels[key] && agentModels[key].trim() ? agentModels[key] : null
    const roleSkills = agent.skills.map((skillKey) => {
      const catalog = skillByKey.get(skillKey)
      return { key: skillKey, name: catalog?.name ?? skillKey }
    })
    roles.push({
      key: agent.key,
      name: agent.name,
      description: agent.description,
      model,
      skills: roleSkills,
    })
  }

  const preset = project.preset
    ? {
        key: project.preset.key,
        name: project.preset.name,
        description: project.preset.description,
      }
    : null

  return {
    preset,
    roles,
    hasContent: Boolean(preset) || roles.length > 0,
  }
}
