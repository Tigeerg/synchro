// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { userSkillsApi } from './endpoints'
import type { UserSkill } from './types'

const API_BASE = '/api/v1'

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function ok204(): Response {
  return new Response(null, { status: 204 })
}

const fetchMock = vi.fn()

function skill(overrides: Partial<UserSkill> = {}): UserSkill {
  return {
    id: 'us1',
    key: 'my-skill',
    name: 'My skill',
    description: 'A test skill',
    role_key: 'analyst',
    user_role_key: null,
    tool_allowlist: ['web_search'],
    enabled: true,
    created_at: '2026-11-14T00:00:00Z',
    ...overrides,
  }
}

describe('userSkillsApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('list() GETs /user-skills and unwraps { items }', async () => {
    const created = skill()
    fetchMock.mockResolvedValue(okJson({ items: [created] }))

    const result = await userSkillsApi.list()

    expect(result).toEqual([created])
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills`)
    expect(init.method ?? 'GET').toBe('GET')
  })

  it('list() also accepts a plain-array response', async () => {
    const created = skill()
    fetchMock.mockResolvedValue(okJson([created]))

    const result = await userSkillsApi.list()

    expect(result).toEqual([created])
  })

  it('create() POSTs the payload to /user-skills', async () => {
    const created = skill()
    fetchMock.mockResolvedValue(okJson(created))
    const payload = {
      name: 'My skill',
      description: 'A test skill',
      instruction_body: 'Do the thing.',
      role_key: 'analyst',
      tool_allowlist: ['web_search'],
    }

    const result = await userSkillsApi.create(payload)

    expect(result).toEqual(created)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills`)
    expect(init.method).toBe('POST')
    const body = JSON.parse(String(init.body))
    expect(body).toEqual(payload)
  })

  it('importSkill() with text posts { source, text }', async () => {
    fetchMock.mockResolvedValue(okJson(skill()))

    await userSkillsApi.importSkill({ source: 'text', text: '# My skill\nBody' })

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills/import`)
    expect(init.method).toBe('POST')
    const body = JSON.parse(String(init.body))
    expect(body).toEqual({ source: 'text', text: '# My skill\nBody' })
    expect(body.github_url).toBeUndefined()
  })

  it('importSkill() with a github_url posts { source, github_url }', async () => {
    fetchMock.mockResolvedValue(okJson(skill()))

    await userSkillsApi.importSkill({ source: 'github_url', github_url: 'https://github.com/x/SKILL.md' })

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills/import`)
    const body = JSON.parse(String(init.body))
    expect(body).toEqual({ source: 'github_url', github_url: 'https://github.com/x/SKILL.md' })
    expect(body.text).toBeUndefined()
  })

  it('update() PATCHes the partial payload to /user-skills/{id}', async () => {
    const updated = skill({ enabled: false })
    fetchMock.mockResolvedValue(okJson(updated))
    const payload = { enabled: false, tool_allowlist: ['run_python'] }

    const result = await userSkillsApi.update('us1', payload)

    expect(result).toEqual(updated)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills/us1`)
    expect(init.method).toBe('PATCH')
    const body = JSON.parse(String(init.body))
    expect(body).toEqual(payload)
  })

  it('remove() DELETEs /user-skills/{id} and ignores a 204 body', async () => {
    fetchMock.mockResolvedValue(ok204())

    await expect(userSkillsApi.remove('us1')).resolves.toBeUndefined()

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-skills/us1`)
    expect(init.method).toBe('DELETE')
  })
})