// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider, useAuth } from './AuthContext'
import { clearTokens, readAccessToken, readRefreshToken, writeTokens } from './tokens'

const language = vi.hoisted(() => ({ language: 'ru', setLanguage: vi.fn() }))
vi.mock('../i18n/LanguageProvider', () => ({
  useLanguage: () => language,
}))

function Probe(): JSX.Element {
  return <div data-testid="status">{useAuth().status}</div>
}

function renderAuth(): void {
  render(
    <MemoryRouter>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </MemoryRouter>,
  )
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const EXPIRED_TOKENS = {
  access_token: 'expired-test-access',
  refresh_token: 'valid-test-refresh',
  token_type: 'bearer' as const,
  expires_in: 0,
}

const USER = {
  id: 'u1',
  email: 'owner@example.com',
  display_name: 'Owner',
  locale: 'ru',
}

afterEach(() => {
  cleanup()
  clearTokens()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('AuthProvider bootstrap', () => {
  it('keeps the refresh token when an expired access token meets an offline refresh', async () => {
    writeTokens(EXPIRED_TOKENS)
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes('/auth/refresh')) {
        throw new TypeError('offline')
      }
      return json({ detail: 'token has expired' }, 401)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderAuth()

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('anonymous'))
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/auth/refresh'))).toBe(true)
    // A temporary outage is not an invalid session: the next load must retry.
    expect(readRefreshToken()).toBe('valid-test-refresh')
    expect(readAccessToken()).toBe('expired-test-access')
  })

  it('restores the session after refreshing an expired access token', async () => {
    writeTokens(EXPIRED_TOKENS)
    let meCalls = 0
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes('/auth/refresh')) {
        return json({ access_token: 'fresh-access', refresh_token: 'fresh-refresh', expires_in: 900 })
      }
      meCalls += 1
      return meCalls === 1 ? json({ detail: 'expired' }, 401) : json(USER)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderAuth()

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('authenticated'))
    expect(readAccessToken()).toBe('fresh-access')
    expect(readRefreshToken()).toBe('fresh-refresh')
  })

  it('clears both tokens when the refresh token is rejected', async () => {
    writeTokens(EXPIRED_TOKENS)
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes('/auth/refresh')) {
        return json({ detail: 'bad refresh' }, 401)
      }
      return json({ detail: 'expired' }, 401)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderAuth()

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('anonymous'))
    expect(readRefreshToken()).toBeNull()
    expect(readAccessToken()).toBeNull()
  })

  it('goes straight to anonymous without stored tokens or requests', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    renderAuth()

    await waitFor(() => expect(screen.getByTestId('status').textContent).toBe('anonymous'))
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
