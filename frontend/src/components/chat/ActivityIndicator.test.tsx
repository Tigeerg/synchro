// @vitest-environment jsdom
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { ActivityIndicator } from './ActivityIndicator'

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

afterEach(() => {
  vi.useRealTimers()
})

describe('ActivityIndicator', () => {
  it('shows the phase and counts elapsed seconds while active', () => {
    vi.useFakeTimers()
    render(<ActivityIndicator active label="Thinking…" />)

    expect(screen.getByText('Thinking…')).toBeTruthy()
    expect(screen.getByText('0s')).toBeTruthy()

    act(() => {
      vi.advanceTimersByTime(2100)
    })
    expect(screen.getByText('2s')).toBeTruthy()
  })

  it('renders nothing when inactive', () => {
    const { container } = render(<ActivityIndicator active={false} label="Thinking…" />)
    expect(container.textContent).toBe('')
  })
})
