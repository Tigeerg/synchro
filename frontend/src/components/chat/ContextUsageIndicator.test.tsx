// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { ConversationContext } from '../../api/types'
import i18n from '../../i18n'
import { ContextUsageIndicator } from './ContextUsageIndicator'

function context(overrides: Partial<ConversationContext> = {}): ConversationContext {
  return {
    model: 'deepseek-v4.1-flash-1214',
    used_tokens: 12000,
    limit_tokens: 128000,
    percent: 9.4,
    parts: {
      system: 1200,
      memory: 800,
      recent: 8400,
      attachments: 1300,
      rules: 300,
    },
    ...overrides,
  }
}

describe('ContextUsageIndicator', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders the compact fill and a per-part breakdown panel', () => {
    render(<ContextUsageIndicator context={context()} />)
    expect(screen.getByText('12K / 128K')).toBeTruthy()
    expect(
      screen.getByLabelText('Model context: 9.4% full (12K of 128K tokens)'),
    ).toBeTruthy()
    expect(screen.getByText('What the model sees')).toBeTruthy()
    expect(screen.getByText('System & server rules')).toBeTruthy()
    expect(screen.getByText('Memory & tool results')).toBeTruthy()
    expect(screen.getByText('Message history')).toBeTruthy()
    expect(screen.getByText('Attachments')).toBeTruthy()
    expect(screen.getByText('Project rules & map')).toBeTruthy()
    expect(screen.getAllByText('1.2K').length).toBeGreaterThan(0)
    expect(screen.getByText('8.4K')).toBeTruthy()
    expect(screen.getByText('12K / 128K (9.4%)')).toBeTruthy()
  })

  it('renders nothing when the context limit is unusable', () => {
    const view = render(
      <ContextUsageIndicator context={context({ limit_tokens: 0 })} />,
    )
    expect(view.container.textContent).toBe('')
  })
})
