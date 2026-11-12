// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { UsageSummary } from '../../api/types'
import { UsagePanel } from './UsagePanel'

const summaryMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  usageApi: {
    summary: (...args: unknown[]) => summaryMock(...args),
  },
}))

function usage(overrides: Partial<UsageSummary> = {}): UsageSummary {
  return {
    input_tokens: 1000,
    output_tokens: 500,
    cost_rub: 1.5,
    messages: 12,
    image_count: 4,
    image_cost_rub: 8,
    ...overrides,
  }
}

describe('UsagePanel', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    summaryMock.mockReset()
  })

  it('shows token, cost and message cards alongside image generation', async () => {
    summaryMock.mockResolvedValue(usage())
    render(<UsagePanel />)
    expect(await screen.findByText('Image generation')).toBeDefined()
    expect(screen.getByText('Input tokens')).toBeDefined()
    expect(screen.getByText('Output tokens')).toBeDefined()
    expect(screen.getByText('Cost')).toBeDefined()
    expect(screen.getByText('Messages')).toBeDefined()
  })

  it('shows the image generation count and cost from the summary', async () => {
    summaryMock.mockResolvedValue(usage({ image_count: 4, image_cost_rub: 8 }))
    render(<UsagePanel />)
    expect(await screen.findByText('Image generation')).toBeDefined()
    // Count is rendered first, followed by the formatted currency cost.
    expect(screen.getByText(/4 · RUB/)).toBeDefined()
  })

  it('renders TTS and STT cards with their values when present', async () => {
    summaryMock.mockResolvedValue(
      usage({ tts_characters: 1500, tts_cost_rub: 3.2, stt_seconds: 42, stt_cost_rub: 1.1 }),
    )
    render(<UsagePanel />)
    expect(await screen.findByText('Speech synthesis (TTS)')).toBeDefined()
    expect(screen.getByText('Speech recognition (STT)')).toBeDefined()
    // TTS: "1,500 chars · RUB 3.2"
    expect(screen.getByText(/1,500 chars · RUB 3\.2/)).toBeDefined()
    // STT: "42 sec · RUB 1.1"
    expect(screen.getByText(/42 sec · RUB 1\.1/)).toBeDefined()
  })

  it('hides the TTS and STT cards when usage is zero', async () => {
    summaryMock.mockResolvedValue(usage())
    render(<UsagePanel />)
    expect(await screen.findByText('Image generation')).toBeDefined()
    expect(screen.queryByText('Speech synthesis (TTS)')).toBeNull()
    expect(screen.queryByText('Speech recognition (STT)')).toBeNull()
  })

  it('shows a skeleton while the summary has not loaded', async () => {
    summaryMock.mockResolvedValue(new Promise(() => {}))
    const { container } = render(<UsagePanel />)
    expect(screen.getByText('Image generation')).toBeDefined()
    expect(container.querySelectorAll('span.animate-pulse').length).toBeGreaterThan(0)
  })
})
