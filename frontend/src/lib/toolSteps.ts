import type { StreamToolEvent } from '../api/types'

export type ToolStepStatus = 'running' | 'ok' | 'error' | 'pending'

export interface ToolStep {
  /** Stable id of this exact tool call (when available). */
  callId?: string
  skill: string
  status: ToolStepStatus
  summary?: string
  detail?: string
}

/**
 * Collapse a stream of tool start/done events into steps.
 *
 * Events with a `callId` are tracked per exact call, so the same skill called
 * several times in a row produces separate steps (OpenCode-style parts). Old
 * servers without `call_id` keep the legacy per-skill grouping.
 */
export function buildSteps(tools: readonly StreamToolEvent[]): ToolStep[] {
  const order: string[] = []
  const byKey = new Map<string, StreamToolEvent>()
  for (const event of tools) {
    const key = event.callId ?? event.skill
    if (!byKey.has(key)) {
      order.push(key)
    }
    byKey.set(key, event)
  }
  return order.map((key) => {
    const event = byKey.get(key)
    if (!event) {
      return { skill: key, status: 'running' }
    }
    const step: ToolStep = { skill: event.skill, status: event.status }
    if (event.callId) {
      step.callId = event.callId
    }
    if (event.summary) {
      step.summary = event.summary
    }
    if (event.detail) {
      step.detail = event.detail
    }
    return step
  })
}
