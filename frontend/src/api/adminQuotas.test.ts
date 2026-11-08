// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { adminApi } from './endpoints'
import type { QuotaRead } from './types'

const API_BASE = '/api/v1'

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fetchMock = vi.fn()

const quota: QuotaRead = {
  user_id: 'user-1',
  email: 'alice@example.com',
  monthly_token_limit: 1000000,
  monthly_cost_limit: 500,
  used_tokens: 250000,
  used_cost_rub: 120.5,
}

describe('adminApi.quotas', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('quotas() GETs /admin/quotas and returns items', async () => {
    fetchMock.mockResolvedValue(okJson({ items: [quota] }))
    const result = await adminApi.quotas()
    expect(result.items).toEqual([quota])
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/admin/quotas`)
    expect(init.method ?? 'GET').toBe('GET')
  })

  it('updateQuota() PATCHes limits to /admin/users/{id}/quotas', async () => {
    fetchMock.mockResolvedValue(okJson(quota))
    const result = await adminApi.updateQuota('user-1', {
      monthly_token_limit: 2000000,
      monthly_cost_limit: null,
    })
    expect(result).toEqual(quota)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/admin/users/user-1/quotas`)
    expect(init.method).toBe('PATCH')
    expect(JSON.parse(String(init.body))).toEqual({
      monthly_token_limit: 2000000,
      monthly_cost_limit: null,
    })
  })

  it('updateQuota() can clear both limits with nulls', async () => {
    fetchMock.mockResolvedValue(okJson({ ...quota, monthly_token_limit: null, monthly_cost_limit: null }))
    await adminApi.updateQuota('user-1', { monthly_token_limit: null, monthly_cost_limit: null })
    const [, init] = fetchMock.mock.calls[0] ?? []
    expect(JSON.parse(String(init?.body))).toEqual({ monthly_token_limit: null, monthly_cost_limit: null })
  })
})
