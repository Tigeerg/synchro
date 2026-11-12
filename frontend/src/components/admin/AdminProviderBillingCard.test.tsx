// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { AdminProviderBillingCard } from './AdminProviderBillingCard'
import type { ProviderBillingSnapshot } from '../../api/types'

const listMock = vi.fn()
const refreshMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    providerBilling: {
      list: (...args: unknown[]) => listMock(...args),
      refresh: (...args: unknown[]) => refreshMock(...args),
    },
  },
}))

const snapshot: ProviderBillingSnapshot = {
  id: 'snap-1',
  provider_profile_id: null,
  period_preset: '30d',
  group_by: 'day,model',
  timezone: 'UTC',
  from_date: '2026-10-13T00:00:00Z',
  to_date: '2026-11-11T23:59:59Z',
  requests: 1234,
  cost_rub: 456.78,
  tool_cost_rub: 0,
  log_cost_rub: 0,
  cache_savings_rub: 0,
  discount_savings_rub: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  cached_tokens: 0,
  reasoning_tokens: 0,
  data: [
    { date: '2026-11-01', model: 'gpt-oss-20b', cost_rub: 100 },
    { date: '2026-11-02', model: 'gpt-oss-20b', cost_rub: 50 },
    { date: '2026-11-01', model: 'deepseek-v3', cost_rub: 30 },
  ],
  created_at: '2026-11-11T10:00:00Z',
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  listMock.mockReset()
  refreshMock.mockReset()
})

describe('AdminProviderBillingCard', () => {
  it('renders the latest snapshot: cost, requests and top models by cost', async () => {
    listMock.mockResolvedValue({ items: [snapshot] })
    render(<AdminProviderBillingCard />)

    expect(await screen.findByText('1,234')).toBeTruthy()
    // Total cost from the snapshot.
    expect(screen.getByText(/456/)).toBeTruthy()
    // Top models aggregated from `data` by cost (gpt-oss-20b = 150, deepseek = 30).
    expect(screen.getByText('gpt-oss-20b')).toBeTruthy()
    expect(screen.getByText('deepseek-v3')).toBeTruthy()
  })

  it('shows a quiet empty state when there is no snapshot', async () => {
    listMock.mockResolvedValue({ items: [] })
    render(<AdminProviderBillingCard />)

    expect(await screen.findByText('No data — click Refresh.')).toBeTruthy()
  })

  it('refresh calls POST and re-renders the new snapshot', async () => {
    listMock.mockResolvedValue({ items: [snapshot] })
    refreshMock.mockResolvedValue({
      ...snapshot,
      requests: 99,
      data: [{ date: '2026-11-03', model: 'new-model', cost_rub: 7 }],
    })
    render(<AdminProviderBillingCard />)
    await screen.findByText('1,234')

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))

    await waitFor(() =>
      expect(refreshMock).toHaveBeenCalledWith({ period: '30d', group_by: 'day,model' }),
    )
    expect(await screen.findByText('99')).toBeTruthy()
    expect(screen.getByText('new-model')).toBeTruthy()
  })
})
