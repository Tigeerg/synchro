// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { agentApi, devicesApi } from './endpoints'
import type { AgentTask } from './types'

const API_BASE = '/api/v1'

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fetchMock = vi.fn()

const task: AgentTask = {
  id: 'task-1',
  device_id: 'dev-1',
  kind: 'run',
  argv: ['git', 'status'],
  cwd: null,
  timeout_seconds: 60,
  status: 'ok',
  exit_code: 0,
  output: 'nothing to commit',
  error: null,
  created_at: '2026-11-08T10:00:00Z',
  updated_at: '2026-11-08T10:00:05Z',
}

describe('devicesApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('list() GETs /devices and returns items', async () => {
    fetchMock.mockResolvedValue(
      okJson({ items: [{ id: 'dev-1', name: 'home', key_prefix: 'sk_agent_ab', last_used_at: null, created_at: '2026-01-01T00:00:00Z' }] }),
    )
    const result = await devicesApi.list()
    expect(result.items).toHaveLength(1)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/devices`)
    expect(init.method ?? 'GET').toBe('GET')
  })

  it('create() POSTs a body { name } and returns device + key', async () => {
    fetchMock.mockResolvedValue(
      okJson({
        device: { id: 'dev-2', name: 'laptop', key_prefix: 'sk_agent_cd', last_used_at: null, created_at: '2026-01-01T00:00:00Z' },
        key: 'sk_agent_cd123',
      }),
    )
    const result = await devicesApi.create('laptop')
    expect(result.key).toBe('sk_agent_cd123')
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/devices`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ name: 'laptop' })
  })

  it('revoke() DELETEs /devices/{id}', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))
    await devicesApi.revoke('dev-9')
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/devices/dev-9`)
    expect(init.method).toBe('DELETE')
  })
})

describe('agentApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('createTask() POSTs argv/cwd/timeout to /agent/tasks', async () => {
    fetchMock.mockResolvedValue(okJson(task))
    const payload = { device_id: 'dev-1', argv: ['git', 'status'], cwd: 'sub', timeout_seconds: 30 }
    const result = await agentApi.createTask(payload)
    expect(result).toEqual(task)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/agent/tasks`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual(payload)
  })

  it('listTasks() GETs /agent/tasks with device_id and limit query params', async () => {
    fetchMock.mockResolvedValue(okJson({ items: [task] }))
    const result = await agentApi.listTasks('dev-1', 50)
    expect(result.items).toEqual([task])
    const [url] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/agent/tasks?device_id=dev-1&limit=50`)
  })

  it('getTask() GETs /agent/tasks/{id}', async () => {
    fetchMock.mockResolvedValue(okJson(task))
    const result = await agentApi.getTask('task-1')
    expect(result.id).toBe('task-1')
    const [url] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/agent/tasks/task-1`)
  })

  it('cancelTask() POSTs to /agent/tasks/{id}/cancel', async () => {
    fetchMock.mockResolvedValue(okJson({ ...task, status: 'cancelled' }))
    const result = await agentApi.cancelTask('task-1')
    expect(result.status).toBe('cancelled')
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/agent/tasks/task-1/cancel`)
    expect(init.method).toBe('POST')
  })
})