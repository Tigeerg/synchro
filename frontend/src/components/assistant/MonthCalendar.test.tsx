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
  it('labels a national holiday with its name and a readable warning-tinted cell', () => {
    render(<MonthCalendar events={[]} selectedDay={null} onSelectDay={vi.fn()} />)

    // 4 November is a fixed national holiday: the cell must say WHICH holiday.
    const label = screen.getByText('День единства')
    expect(label).toBeTruthy()
    expect(label.className).toContain('text-warning')
    expect(label.getAttribute('title')).toBe('День народного единства')

    const cell = label.closest('button')
    expect(cell).not.toBeNull()
    expect(cell?.className).toContain('bg-warning')
    expect(cell?.getAttribute('aria-label')).toMatch(/День народного единства/i)
  })
})
