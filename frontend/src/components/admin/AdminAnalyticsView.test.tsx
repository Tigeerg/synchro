// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminAnalyticsView } from './AdminAnalyticsView'
import type { AnalyticsResponse, ProviderBillingSnapshot } from '../../api/types'

const analyticsMock = vi.fn()
const billingRefreshMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    analytics: (...args: unknown[]) => analyticsMock(...args),
    providerBilling: {
      list: vi.fn(),
      refresh: (...args: unknown[]) => billingRefreshMock(...args),
    },
  },
}))

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ user: { is_owner: true } }),
}))

const analytics30: AnalyticsResponse = {
  period: { days: 30, from: '2026-10-13T00:00:00Z', to: '2026-11-11T23:59:59Z' },
  totals: {
    users: 1,
    conversations: 2,
    messages: 3,
    input_tokens: 100,
    output_tokens: 50,
    cost_rub: 28.68,
    by_tier: { platform_cost_rub: 20.4, byok_cost_rub: 8.28 },
  },
  users: [],
  projects: [],
  presets: [],
  models: [],
  daily: [],
}

const analytics7: AnalyticsResponse = {
  ...analytics30,
  period: { days: 7, from: '2026-11-05T00:00:00Z', to: '2026-11-11T23:59:59Z' },
}

const snapshot: ProviderBillingSnapshot = {
  id: 'snap-1',
  provider_profile_id: null,
  period_preset: null,
  group_by: 'day,model',
  timezone: 'UTC',
  from_date: '2026-10-13T00:00:00Z',
  to_date: '2026-11-11T23:59:59Z',
  requests: 1234,
  cost_rub: 133.26,
  tool_cost_rub: 0,
  log_cost_rub: 0,
  cache_savings_rub: 0,
  discount_savings_rub: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  cached_tokens: 0,
  reasoning_tokens: 0,
  data: [],
  created_at: '2026-11-11T10:00:00Z',
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  analyticsMock.mockReset()
  billingRefreshMock.mockReset()
  analyticsMock.mockResolvedValue(analytics30)
})

describe('AdminAnalyticsView', () => {
  it('shows actual provider spend, our estimate and the delta', async () => {
    billingRefreshMock.mockResolvedValue(snapshot)
    render(
      <MemoryRouter>
        <AdminAnalyticsView />
      </MemoryRouter>,
    )

    // Actual is the lead value.
    expect(await screen.findByText(/133\.26/)).toBeTruthy()
    // Estimate is secondary.
    expect(screen.getByText(/Our estimate: RUB 28\.68/)).toBeTruthy()
    // Delta = 133.26 - 28.68 = 104.58.
    expect(screen.getByText(/104\.58/)).toBeTruthy()
  })

  it('requests a billing refresh for the exact analytics window', async () => {
    billingRefreshMock.mockResolvedValue(snapshot)
    render(
      <MemoryRouter>
        <AdminAnalyticsView />
      </MemoryRouter>,
    )

    await waitFor(() =>
      expect(billingRefreshMock).toHaveBeenCalledWith({
        from: '2026-10-13T00:00:00Z',
        to: '2026-11-11T23:59:59Z',
        group_by: 'day,model',
      }),
    )
  })

  it('refreshes billing with the new window when the period changes', async () => {
    analyticsMock.mockImplementation(({ days }: { days: number }) =>
      Promise.resolve(days === 7 ? analytics7 : analytics30),
    )
    billingRefreshMock.mockResolvedValue(snapshot)
    render(
      <MemoryRouter>
        <AdminAnalyticsView />
      </MemoryRouter>,
    )
    await screen.findByText(/133\.26/)

    fireEvent.click(screen.getByRole('button', { name: '7 days' }))

    await waitFor(() =>
      expect(billingRefreshMock).toHaveBeenLastCalledWith({
        from: '2026-11-05T00:00:00Z',
        to: '2026-11-11T23:59:59Z',
        group_by: 'day,model',
      }),
    )
  })

  it('degrades quietly when billing refresh fails and offers a retry', async () => {
    billingRefreshMock.mockRejectedValue(new Error('boom'))
    render(
      <MemoryRouter>
        <AdminAnalyticsView />
      </MemoryRouter>,
    )

    expect(await screen.findByText(/actual unavailable/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeTruthy()
    // The estimate table still renders.
    expect(screen.getByText('Input tokens')).toBeTruthy()
  })

  it('shows the approximate platform vs user key split from totals.by_tier', async () => {
    analyticsMock.mockResolvedValue(analytics30)
    billingRefreshMock.mockResolvedValue(snapshot)
    render(
      <MemoryRouter>
        <AdminAnalyticsView />
      </MemoryRouter>,
    )

    // formatRub: 20.4 → "RUB 20.4", 8.28 → "RUB 8.28".
    expect(await screen.findByText(/Platform keys: RUB 20\.4/)).toBeTruthy()
    expect(screen.getByText(/User keys: RUB 8\.28/)).toBeTruthy()
  })
})
