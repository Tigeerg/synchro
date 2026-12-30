import type { StreamToolEvent } from '../api/types'

export type ToolStepStatus = 'running' | 'ok' | 'error' | 'pending'

export interface ToolStep {
  /** Stable id of this exact tool call (when available). */
  callId?: string
  skill: string
  status: ToolStepStatus
  summary?: string
  detail?: string
  /** Short safe action hint (search query, page host, file path…). */
  action?: string
}

const TOOL_VERB_KEYS: Record<string, string> = {
  web_search: 'steps.actions.webSearch',
  research: 'steps.actions.research',
  fetch_url: 'steps.actions.fetchUrl',
  browser_read: 'steps.actions.fetchUrl',
  read_file: 'steps.actions.readFile',
  write_file: 'steps.actions.writeFile',
  apply_diff: 'steps.actions.editFile',
  edit_file: 'steps.actions.editFile',
  list_files: 'steps.actions.listFiles',
  search_files: 'steps.actions.searchFiles',
  run_python: 'steps.actions.runPython',
  run_project_tests: 'steps.actions.runPython',
  create_chart: 'steps.actions.createChart',
  create_diagram: 'steps.actions.createDiagram',
  create_drawio: 'steps.actions.createDiagram',
  render_svg: 'steps.actions.renderSvg',
  doc_generate: 'steps.actions.createDoc',
  doc_edit: 'steps.actions.createDoc',
  spreadsheet_read: 'steps.actions.spreadsheet',
  spreadsheet_edit: 'steps.actions.spreadsheet',
  send_file: 'steps.actions.sendFile',
  update_plan: 'steps.actions.updatePlan',
}

/** i18n key for a human-readable verb of a tool, or null to use its name. */
export function toolVerbKey(skill: string): string | null {
  return TOOL_VERB_KEYS[skill] ?? null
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
    if (event.action) {
      step.action = event.action
    }
    return step
  })
}
