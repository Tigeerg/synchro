import type { Agent, Preset } from '../api/types'

export interface PresetSelection {
  agentKeys: string[]
  defaultAgentKey: string
}

/**
 * A preset defines the starting set of project agents. Keep the order from the
 * catalog, drop duplicates and fall back to the first agent as the default.
 */
export function presetAgentSelection(preset: Preset | null | undefined): PresetSelection {
  const agentKeys = Array.from(new Set(preset?.default_agent_keys ?? []))
  return { agentKeys, defaultAgentKey: agentKeys[0] ?? '' }
}

export function findAgent(agents: Agent[], key: string | null | undefined): Agent | undefined {
  if (!key) {
    return undefined
  }
  return agents.find((agent) => agent.key === key)
}

export function agentName(agents: Agent[], key: string | null | undefined): string {
  return findAgent(agents, key)?.name ?? key ?? ''
}
