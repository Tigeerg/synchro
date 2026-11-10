// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { QuotaRead } from '../../api/types'
import { QuotasSection, parseLimitInput, QuotaIndicator } from './QuotasSection'

const quotasMock = vi.fn()
const updateQuotaMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  adminApi: {
    quotas: (...args: unknown[]) => quotasMock(...args),
    updateQuota: (...args: unknown[]) => updateQuotaMock(...args),
  },
}))

const quota: QuotaRead = {
  user_id: 'u1',
  email: 'a@example.com',
  monthly_token_limit: 1000,
  monthly_cost_limit: 100,
  used_tokens: 950,
  used_cost_rub: 120,
}

const unlimited: QuotaRead = {
  user_id: 'u2',
  email: 'b@example.com',
  monthly_token_limit: null,
  monthly_cost_limit: null,
  used_tokens: 10,
  used_cost_rub: 1,
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  quotasMock.mockReset()
  updateQuotaMock.mockReset()
})

describe('parseLimitInput', () => {
  it('turns an empty value into null (no limit)', () => {
    expect(parseLimitInput('')).toBeNull()
    expect(parseLimitInput('   ')).toBeNull()
  })

  it('accepts non-negative numbers', () => {
    expect(parseLimitInput('0')).toBe(0)
    expect(parseLimitInput('500')).toBe(500)
    expect(parseLimitInput('12.5')).toBe(12.5)
  })

  it('rejects negatives and non-numeric input', () => {
    expect(parseLimitInput('-5')).toBe('invalid')
    expect(parseLimitInput('abc')).toBe('invalid')
  })
})

describe('QuotasSection', () => {
  it('renders users with usage, limits and unlimited fallback', async () => {
    quotasMock.mockResolvedValue({ items: [quota, unlimited] })
    render(<QuotasSection />)

    expect(await screen.findByText('a@example.com')).toBeTruthy()
    expect(screen.getByText('b@example.com')).toBeTruthy()
    // The near (95% token) and exceeded (120% cost) badges are visible.
    expect(screen.getAllByText('near the limit').length).toBeGreaterThan(0)
    expect(screen.getAllByText('limit exceeded').length).toBeGreaterThan(0)
  })

  it('shows an error banner on a failed load', async () => {
    quotasMock.mockRejectedValue(new TypeError('Failed to fetch'))
    render(<QuotasSection />)
    expect(await screen.findByText(/Could not load quotas/)).toBeTruthy()
  })

  it('saves edited limits via PATCH and updates the row', async () => {
    const updated: QuotaRead = { ...quota, monthly_token_limit: 2000, used_tokens: 300 }
    updateQuotaMock.mockResolvedValue(updated)
    quotasMock.mockResolvedValue({ items: [quota] })
    render(<QuotasSection />)

    await screen.findByText('a@example.com')
    fireEvent.click(screen.getByRole('button', { name: 'Edit quotas for a@example.com' }))

    fireEvent.change(screen.getByLabelText('Token limit'), { target: { value: '2000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save quotas for a@example.com' }))

    await waitFor(() => expect(updateQuotaMock).toHaveBeenCalledTimes(1))
    expect(updateQuotaMock).toHaveBeenCalledWith('u1', {
      monthly_token_limit: 2000,
      monthly_cost_limit: 100,
    })
    expect(await screen.findByText('Saved')).toBeTruthy()
  })

  it('rejects an invalid value without calling the API', async () => {
    quotasMock.mockResolvedValue({ items: [quota] })
    render(<QuotasSection />)

    await screen.findByText('a@example.com')
    fireEvent.click(screen.getByRole('button', { name: 'Edit quotas for a@example.com' }))

    fireEvent.change(screen.getByLabelText('Token limit'), { target: { value: '-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save quotas for a@example.com' }))

    expect(await screen.findByText('Value must be a number from 0.')).toBeTruthy()
    expect(updateQuotaMock).not.toHaveBeenCalled()
  })

  it('clears both limits with the reset action', async () => {
    const cleared: QuotaRead = { ...quota, monthly_token_limit: null, monthly_cost_limit: null }
    updateQuotaMock.mockResolvedValue(cleared)
    quotasMock.mockResolvedValue({ items: [quota] })
    render(<QuotasSection />)

    await screen.findByText('a@example.com')
    fireEvent.click(screen.getByRole('button', { name: 'Edit quotas for a@example.com' }))
    fireEvent.click(screen.getByRole('button', { name: 'Clear limits for a@example.com' }))

    await waitFor(() => expect(updateQuotaMock).toHaveBeenCalledTimes(1))
    expect(updateQuotaMock).toHaveBeenCalledWith('u1', {
      monthly_token_limit: null,
      monthly_cost_limit: null,
    })
  })

  it('shows a clear message on a network failure during save', async () => {
    updateQuotaMock.mockRejectedValue(new TypeError('Failed to fetch'))
    quotasMock.mockResolvedValue({ items: [quota] })
    render(<QuotasSection />)

    await screen.findByText('a@example.com')
    fireEvent.click(screen.getByRole('button', { name: 'Edit quotas for a@example.com' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save quotas for a@example.com' }))

    expect(
      await screen.findByText('No connection to the server. Check your internet and try again.'),
    ).toBeTruthy()
  })
})

// BUG-002: the "near limit" badge must appear only at >=80% of a limit.
describe('QuotaIndicator', () => {
  it('renders nothing when usage is below 80% of the limit', () => {
    render(<QuotaIndicator used={7.76} limit={5000} />)
    expect(screen.queryByText(i18n.t('admin.quotas.near'))).toBeNull()
    expect(screen.queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('renders nothing when there is no limit', () => {
    render(<QuotaIndicator used={100} limit={null} />)
    expect(screen.queryByText(i18n.t('admin.quotas.near'))).toBeNull()
    expect(screen.queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('shows the near badge between 80% and 99%', () => {
    render(<QuotaIndicator used={85} limit={100} />)
    expect(screen.getByText(i18n.t('admin.quotas.near'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('shows the exceeded badge at or above 100%', () => {
    render(<QuotaIndicator used={120} limit={100} />)
    expect(screen.getByText(i18n.t('admin.quotas.exceeded'))).toBeTruthy()
  })
})
