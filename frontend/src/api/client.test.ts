// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'

const tokens = vi.hoisted(() => ({
  readAccessToken: vi.fn((): string | null => 'access-1'),
  readRefreshToken: vi.fn((): string | null => 'refresh-1'),
  writeTokens: vi.fn(),
  clearTokens: vi.fn(),
}))

vi.mock('../auth/tokens', () => tokens)

import { AUTH_EXPIRED_EVENT, authFetch } from './client'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function tokensResponse(): Response {
  return jsonResponse({
    access_token: 'access-2',
    refresh_token: 'refresh-2',
    expires_in: 900,
  })
}

describe('authFetch session refresh', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    tokens.readAccessToken.mockReturnValue('access-1')
    tokens.readRefreshToken.mockReturnValue('refresh-1')
    tokens.writeTokens.mockClear()
    tokens.clearTokens.mockClear()
    window.history.replaceState(null, '', '/')
  })

  it('refreshes once after a 401 and retries the original request', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'expired' }, 401))
      .mockResolvedValueOnce(tokensResponse())
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)

    const response = await authFetch('/conversations')

    expect(response.status).toBe(200)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(tokens.writeTokens).toHaveBeenCalledWith(
      expect.objectContaining({ access_token: 'access-2', refresh_token: 'refresh-2' }),
    )
    const retried = fetchMock.mock.calls[2][1] as RequestInit
    expect((retried.headers as Headers).get('Authorization')).toBe('Bearer access-1')
  })

  it('shares one refresh between concurrent 401 responses', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes('/auth/refresh')) {
        return tokensResponse()
      }
      // Both original requests start with a 401.
      return jsonResponse({ detail: 'expired' }, 401)
    })
    vi.stubGlobal('fetch', fetchMock)

    const [first, second] = await Promise.all([
      authFetch('/conversations'),
      authFetch('/projects'),
    ])

    expect(first.status).toBe(401)
    expect(second.status).toBe(401)
    const refreshCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes('/auth/refresh'),
    )
    expect(refreshCalls).toHaveLength(1)
  })

  it('clears the session when refresh is rejected', async () => {
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'expired' }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: 'bad refresh' }, 401))
    vi.stubGlobal('fetch', fetchMock)

    await authFetch('/conversations')

    expect(tokens.clearTokens).toHaveBeenCalled()
    expect(expired).toHaveBeenCalledTimes(1)
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired)
  })

  it('keeps the stored session when refresh fails for network reasons', async () => {
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'expired' }, 401))
      .mockRejectedValueOnce(new TypeError('offline'))
    vi.stubGlobal('fetch', fetchMock)

    await expect(authFetch('/conversations')).rejects.toMatchObject({
      status: 0,
      code: 'network',
    })

    expect(tokens.clearTokens).not.toHaveBeenCalled()
    expect(expired).not.toHaveBeenCalled()
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired)
  })

  it('does not try to refresh the auth endpoints themselves', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'bad' }, 401))
    vi.stubGlobal('fetch', fetchMock)

    await authFetch('/auth/login')

    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('expires the session on a 401 when there is no refresh token', async () => {
    tokens.readRefreshToken.mockReturnValue(null)
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'expired' }, 401))
    vi.stubGlobal('fetch', fetchMock)

    await authFetch('/conversations')

    expect(tokens.clearTokens).toHaveBeenCalled()
    expect(expired).toHaveBeenCalledTimes(1)
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired)
  })

  it('does not refresh when the caller opts out (allowRefresh=false)', async () => {
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'expired' }, 401))
    vi.stubGlobal('fetch', fetchMock)

    await authFetch('/conversations', {}, false)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(tokens.clearTokens).toHaveBeenCalled()
    expect(expired).toHaveBeenCalledTimes(1)
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired)
  })
})
