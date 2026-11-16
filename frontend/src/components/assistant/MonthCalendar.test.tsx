// @vitest-environment jsdom
import { render, screen } from '@testing-library/react'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { MonthCalendar } from './MonthCalendar'

beforeAll(async () => {
  await i18n.changeLanguage('ru')
  // Freeze "today" so the grid always shows November 2026.
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-11-16T10:00:00Z'))
})

afterAll(() => {
  vi.useRealTimers()
})

describe('MonthCalendar holidays', () => {
  it('labels a national holiday with a readable warning-tinted cell', () => {
    render(<MonthCalendar events={[]} selectedDay={null} onSelectDay={vi.fn()} />)

    // 4 November is a fixed national holiday and must carry a short label.
    const label = screen.getByText('4 ноя')
    expect(label).toBeTruthy()
    expect(label.className).toContain('text-warning')

    const cell = label.closest('button')
    expect(cell).not.toBeNull()
    expect(cell?.className).toContain('bg-warning')
    expect(cell?.getAttribute('aria-label')).toMatch(/4 ноября/i)
  })
})
