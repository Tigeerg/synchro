// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminOverviewView } from './AdminOverviewView'
import type { AnalyticsResponse, DiagnosticsSnapshot, ProviderBillingSnapshot } from '../../api/types'

const analyticsMock = vi.fn()
const diagnosticsMock = vi.fn()
const billingRefreshMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    analytics: (...args: unknown[]) => analyticsMock(...args),
    diagnostics: (...args: unknown[]) => diagnosticsMock(...args),
    providerBilling: {
      list: vi.fn(),
      refresh: (...args: unknown[]) => billingRefreshMock(...args),
    },
  },
}))

vi.mock('./AdminProviderBillingCard', () => ({
  AdminProviderBillingCard: () => <div>BILLING-CARD</div>,
}))

const analytics7: AnalyticsResponse = {
  period: { days: 7, from: '2026-11-05T00:00:00Z', to: '2026-11-11T23:59:59Z' },
  totals: {
    users: 1,
    conversations: 2,
    messages: 3,
    input_tokens: 100,
    output_tokens: 50,
    cost_rub: 28.68,
  },
  users: [],
  projects: [],
  presets: [],
  models: [],
  daily: [],
}

const snapshot: ProviderBillingSnapshot = {
  id: 'snap-1',
  provider_profile_id: null,
  period_preset: null,
  group_by: 'day,model',
  timezone: 'UTC',
  from_date: '2026-11-05T00:00:00Z',
  to_date: '2026-11-11T23:59:59Z',
  requests: 456,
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

const diagnostics: DiagnosticsSnapshot = {
  collected_at: '2026-11-11T10:00:00Z',
  stale: false,
  host: {
    uptime_seconds: 1000,
    cpu_count: 4,
    cpu_percent: 12,
    load: [0.1, 0.2, 0.3],
    memory: { total_bytes: 1000, used_bytes: 500, swap_total_bytes: 0, swap_used_bytes: 0 },
    disk: { total_bytes: 1000, used_bytes: 300 },
  },
  containers: [],
  app: { version: 'x', migration: 'x', provider: 'mock' },
  db: { size_bytes: 1, users: 1, conversations: 1, messages: 1 },
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  analyticsMock.mockReset()
  diagnosticsMock.mockReset()
  billingRefreshMock.mockReset()
  analyticsMock.mockResolvedValue(analytics7)
  diagnosticsMock.mockResolvedValue(diagnostics)
})

describe('AdminOverviewView', () => {
  it('leads the cost card with actual provider spend and labels our estimate', async () => {
    billingRefreshMock.mockResolvedValue(snapshot)
    render(<AdminOverviewView />)

    // Headline is the actual provider spend.
    expect(await screen.findByText(/133\.26/)).toBeTruthy()
    // Sublabel is our estimate.
    expect(screen.getByText(/our estimate:/)).toBeTruthy()
    expect(screen.getByText(/28\.68/)).toBeTruthy()
  })

  it('fetches the actual provider spend for the 7-day window', async () => {
    billingRefreshMock.mockResolvedValue(snapshot)
    render(<AdminOverviewView />)

    await waitFor(() =>
      expect(billingRefreshMock).toHaveBeenCalledWith({ period: '7d', group_by: 'day,model' }),
    )
  })

  it('falls back to the estimate labelled as such when billing is unavailable', async () => {
    billingRefreshMock.mockRejectedValue(new Error('boom'))
    render(<AdminOverviewView />)

    // Headline falls back to the estimate (28.68).
    expect(await screen.findByText(/28\.68/)).toBeTruthy()
    expect(screen.getByText('estimate')).toBeTruthy()
    // The rest of the overview still renders.
    expect(screen.getByText('Messages')).toBeTruthy()
  })
})
