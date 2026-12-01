import type { StreamToolEvent } from '../api/types'

export type ToolStepStatus = 'running' | 'ok' | 'error' | 'pending'

export interface ToolStep {
  skill: string
  status: ToolStepStatus
  summary?: string
  detail?: string
}

/**
 * Collapse a stream of tool start/done events into one compact step per skill,
 * preserving first-appearance order. The last event for a skill carries the
 * final status and summary; a start that never receives a done stays "running".
 */
export function buildSteps(tools: readonly StreamToolEvent[]): ToolStep[] {
  const order: string[] = []
  const bySkill = new Map<string, StreamToolEvent>()
  for (const event of tools) {
    if (!bySkill.has(event.skill)) {
      order.push(event.skill)
    }
    bySkill.set(event.skill, event)
  }
  return order.map((skill) => {
    const event = bySkill.get(skill)
    if (!event) {
      return { skill, status: 'running' }
    }
    const step: ToolStep = { skill: event.skill, status: event.status }
    if (event.summary) {
      step.summary = event.summary
    }
    if (event.detail) {
      step.detail = event.detail
    }
    return step
  })
}