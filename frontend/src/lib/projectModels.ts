import type { Model, ProviderProfile } from '../api/types'

/** `{ <agent_key>: <model_id> }`. An empty string means "use the project default model". */
export type AgentModels = Record<string, string>

/**
 * The model ids a role can pick: the selected provider profile's models when a
 * provider is chosen, otherwise the global server models (fallback).
 */
export function roleModelOptions(
  providerProfileId: string,
  providerProfiles: ProviderProfile[],
  globalModels: Model[],
): string[] {
  if (providerProfileId) {
    const profile = providerProfiles.find((item) => item.id === providerProfileId)
    return profile ? profile.models : []
  }
  return globalModels.map((model) => model.id)
}

/** Drop entries for roles that are no longer selected. */
export function pruneAgentModelsByRoles(
  agentModels: AgentModels,
  roles: string[],
): AgentModels {
  const roleSet = new Set(roles)
  const next: AgentModels = {}
  for (const [key, model] of Object.entries(agentModels)) {
    if (roleSet.has(key)) {
      next[key] = model
    }
  }
  return next
}

/** Reset entries whose model is not offered by the current provider/global choice. */
export function pruneAgentModelsByAvailable(
  agentModels: AgentModels,
  available: string[],
): AgentModels {
  const offered = new Set(available)
  const next: AgentModels = {}
  for (const [key, model] of Object.entries(agentModels)) {
    next[key] = offered.has(model) ? model : ''
  }
  return next
}

/** Keep only filled (non-empty) entries for the submit payload. */
export function compactAgentModels(agentModels: AgentModels): AgentModels {
  const next: AgentModels = {}
  for (const [key, model] of Object.entries(agentModels)) {
    if (model && model.trim()) {
      next[key] = model.trim()
    }
  }
  return next
}