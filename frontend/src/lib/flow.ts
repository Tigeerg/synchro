import type { ProjectDetail } from '../api/types'

/**
 * A promoted Flow exchange is assigned to the project default role. Guard
 * against stale project details whose default role is no longer in the list.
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

export function isPromoteReady(projectId: string, agentKey: string): boolean {
  return Boolean(projectId && agentKey)
}
