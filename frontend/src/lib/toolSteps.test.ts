import { describe, expect, it } from 'vitest'
import type { StreamToolEvent } from '../api/types'
import { buildSteps } from './toolSteps'

function tool(
  overrides: Partial<StreamToolEvent> & Pick<StreamToolEvent, 'skill'>,
): StreamToolEvent {
  return { phase: 'done', status: 'ok', ...overrides }
}

describe('buildSteps', () => {
  it('returns an empty list for no tool events', () => {
    expect(buildSteps([])).toEqual([])
  })

  it('groups start/done events of one skill into a single step', () => {
    const tools = [
      tool({ skill: 'web_search', phase: 'start', status: 'running' }),
      tool({ skill: 'web_search', phase: 'done', status: 'ok', summary: '3 results' }),
    ]
    expect(buildSteps(tools)).toEqual([
      { skill: 'web_search', status: 'ok', summary: '3 results' },
    ])
  })

  it('keeps multiple skills in first-appearance order', () => {
    const tools = [
      tool({ skill: 'web_search', phase: 'done', status: 'ok', summary: 'a' }),
      tool({ skill: 'read_file', phase: 'start', status: 'running' }),
      tool({ skill: 'code_run', phase: 'done', status: 'error', summary: 'exit 1' }),
    ]
    expect(buildSteps(tools).map((step) => step.skill)).toEqual([
      'web_search',
      'read_file',
      'code_run',
    ])
  })

  it('carries the error status and summary from the final event', () => {
    const tools = [
      tool({ skill: 'code_run', phase: 'start', status: 'running' }),
      tool({ skill: 'code_run', phase: 'done', status: 'error', summary: 'timeout' }),
    ]
    expect(buildSteps(tools)).toEqual([
      { skill: 'code_run', status: 'error', summary: 'timeout' },
    ])
  })

  it('keeps a step running when the start never resolves', () => {
    expect(buildSteps([tool({ skill: 'web_search', phase: 'start', status: 'running' })])).toEqual(
      [{ skill: 'web_search', status: 'running' }],
    )
  })

  it('omits the summary field when the final event has none', () => {
    const step = buildSteps([tool({ skill: 'web_search', phase: 'done', status: 'ok' })])[0]
    expect(step).toEqual({ skill: 'web_search', status: 'ok' })
  })

  it('keeps repeated calls of the same skill as separate steps when callId is set', () => {
    const tools = [
      tool({ skill: 'run_python', phase: 'start', status: 'running', callId: 'c1' }),
      tool({ skill: 'run_python', phase: 'done', status: 'ok', callId: 'c1', summary: '1' }),
      tool({ skill: 'run_python', phase: 'start', status: 'running', callId: 'c2' }),
      tool({ skill: 'run_python', phase: 'done', status: 'ok', callId: 'c2', summary: '2' }),
    ]
    expect(buildSteps(tools)).toEqual([
      { callId: 'c1', skill: 'run_python', status: 'ok', summary: '1' },
      { callId: 'c2', skill: 'run_python', status: 'ok', summary: '2' },
    ])
  })
})