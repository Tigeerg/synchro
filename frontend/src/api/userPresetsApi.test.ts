// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { userPresetsApi, userRolesApi } from './endpoints'
import type { UserPreset, UserRole } from './types'

const API_BASE = '/api/v1'

function okJson(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fetchMock = vi.fn()

const userPreset: UserPreset = {
  id: 'p1',
  name: 'My preset',
  description: 'Mine',
  base_preset_key: 'personal_assistant',
  override_instructions: 'Be nicer',
  replace_instructions: false,
  enabled: true,
  roles: [
    {
      role_key: 'assistant',
      user_role_key: null,
      extra_skills: [],
      overrides: null,
      model: null,
      position: 0,
      enabled: true,
    },
  ],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const userRole: UserRole = {
  id: 'r1',
  key: 'my-role',
  name: 'My role',
  system_prompt: 'You are my assistant.',
  skills: ['web_search'],
}

describe('userPresetsApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('list() GETs /user-presets', async () => {
    fetchMock.mockResolvedValue(okJson({ items: [userPreset] }))
    const result = await userPresetsApi.list()
    expect(result.items).toEqual([userPreset])
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-presets`)
    expect(init.method ?? 'GET').toBe('GET')
  })

  it('get() GETs /user-presets/{id}', async () => {
    fetchMock.mockResolvedValue(okJson(userPreset))
    const result = await userPresetsApi.get('p1')
    expect(result.id).toBe('p1')
    const [url] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-presets/p1`)
  })

  it('create() POSTs with base_preset_key to duplicate, never instructions', async () => {
    fetchMock.mockResolvedValue(okJson(userPreset, 201))
    const payload = {
      name: 'My preset',
      base_preset_key: 'personal_assistant',
      override_instructions: 'Be nicer',
      replace_instructions: false,
      roles: [{ role_key: 'assistant' }],
    }
    const result = await userPresetsApi.create(payload)
    expect(result.id).toBe('p1')
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-presets`)
    expect(init.method).toBe('POST')
    const body = JSON.parse(String(init.body)) as Record<string, unknown>
    expect(body).toEqual({
      name: 'My preset',
      base_preset_key: 'personal_assistant',
      override_instructions: 'Be nicer',
      replace_instructions: false,
      roles: [{ role_key: 'assistant' }],
    })
    expect('instructions' in body).toBe(false)
  })

  it('update() PATCHes and remove() DELETEs /user-presets/{id}', async () => {
    fetchMock.mockResolvedValue(okJson({ ...userPreset, name: 'Renamed' }))
    const result = await userPresetsApi.update('p1', { name: 'Renamed' })
    expect(result.name).toBe('Renamed')
    const [patchUrl, patchInit] = fetchMock.mock.calls[0] ?? []
    expect(patchUrl).toBe(`${API_BASE}/user-presets/p1`)
    expect(patchInit.method).toBe('PATCH')
    expect(JSON.parse(String(patchInit.body))).toEqual({ name: 'Renamed' })

    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))
    await userPresetsApi.remove('p1')
    const [delUrl, delInit] = fetchMock.mock.calls[1] ?? []
    expect(delUrl).toBe(`${API_BASE}/user-presets/p1`)
    expect(delInit.method).toBe('DELETE')
  })
})

describe('userRolesApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('list() GETs /user-roles', async () => {
    fetchMock.mockResolvedValue(okJson({ items: [userRole] }))
    const result = await userRolesApi.list()
    expect(result.items).toEqual([userRole])
    const [url] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-roles`)
  })

  it('create() POSTs the user prompt and skills to /user-roles', async () => {
    fetchMock.mockResolvedValue(okJson(userRole, 201))
    await userRolesApi.create({ name: 'My role', system_prompt: 'You are my assistant.', skills: ['web_search'] })
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/user-roles`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({
      name: 'My role',
      system_prompt: 'You are my assistant.',
      skills: ['web_search'],
    })
  })
})
