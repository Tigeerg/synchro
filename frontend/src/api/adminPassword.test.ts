// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { adminApi } from './endpoints'
import type { AdminPasswordResetResponse } from './types'

const API_BASE = '/api/v1'

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fetchMock = vi.fn()

describe('adminApi.resetPassword', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  const response: AdminPasswordResetResponse = { email: 'a@example.com', password: 'generated-pass' }

  it('POSTs an empty body to /admin/users/{id}/password to generate a password', async () => {
    fetchMock.mockResolvedValue(okJson(response))
    const result = await adminApi.resetPassword('user-1')
    expect(result).toEqual(response)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/admin/users/user-1/password`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({})
  })

  it('sends the owner-provided password when given', async () => {
    fetchMock.mockResolvedValue(okJson(response))
    await adminApi.resetPassword('user-1', { new_password: 'my-password-123' })
    const [, init] = fetchMock.mock.calls[0] ?? []
    expect(JSON.parse(String(init.body))).toEqual({ new_password: 'my-password-123' })
  })

  it('allows explicit new_password null to trigger generation', async () => {
    fetchMock.mockResolvedValue(okJson(response))
    await adminApi.resetPassword('user-1', { new_password: null })
    const [, init] = fetchMock.mock.calls[0] ?? []
    expect(JSON.parse(String(init.body))).toEqual({ new_password: null })
  })
})