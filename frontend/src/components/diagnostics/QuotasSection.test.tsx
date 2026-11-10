// @vitest-environment jsdom
import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import { QuotaIndicator } from './QuotasSection'

// BUG-002: the "near limit" badge must appear only at >=80% of a limit.
describe('QuotaIndicator (BUG-002)', () => {
  it('renders nothing when usage is below 80% of the limit', () => {
    const { queryByText } = render(<QuotaIndicator used={7.76} limit={5000} />)
    expect(queryByText(i18n.t('admin.quotas.near'))).toBeNull()
    expect(queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('renders nothing when there is no limit', () => {
    const { queryByText } = render(<QuotaIndicator used={100} limit={null} />)
    expect(queryByText(i18n.t('admin.quotas.near'))).toBeNull()
    expect(queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('shows the near badge between 80% and 99%', () => {
    const { getByText, queryByText } = render(<QuotaIndicator used={85} limit={100} />)
    expect(getByText(i18n.t('admin.quotas.near'))).toBeTruthy()
    expect(queryByText(i18n.t('admin.quotas.exceeded'))).toBeNull()
  })

  it('shows the exceeded badge at or above 100%', () => {
    const { getByText } = render(<QuotaIndicator used={120} limit={100} />)
    expect(getByText(i18n.t('admin.quotas.exceeded'))).toBeTruthy()
  })
})
