import type { ProjectDetail } from '../api/types'

/**
 * Resolve the default role for a promoted Flow exchange. Roles are chosen per
 * chat, so a project may have none: the returned key is the project default
 * role, the first available role, or an empty string when the project has no
 * roles (callers then omit `agent_key` and promote without a role).
 */
export function defaultPromoteAgentKey(project: ProjectDetail | null): string {
  if (!project) {
    return ''
  }
  const keys = project.agents.map((agent) => agent.key)
  if (keys.includes(project.default_agent_key)) {
    return project.default_agent_key
  }
  return keys[0] ?? ''
}

/**
 * A promoted Flow exchange only needs a target project; the role is optional
 * (omitted when the project has none). The agent key is passed separately, not
 * gated here.
 */
export function isPromoteReady(projectId: string): boolean {
  return Boolean(projectId)
}
