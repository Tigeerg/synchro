import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { CalendarEvent, Task } from '../../api/types'
import { cn } from '../../lib/cn'
import { holidayFor } from '../../lib/holidays'
import { Button } from '../ui/Button'
import { ChevronLeftIcon } from '../ui/Icons'

function dayKey(date: Date): string {
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`
}

function startOfGrid(year: number, month: number): Date {
  const first = new Date(year, month, 1)
  // Monday-first grid.
  const offset = (first.getDay() + 6) % 7
  return new Date(year, month, 1 - offset)
}

/**
 * Classic month calendar: weekday header, 6-week grid, events per day.
 * National holidays are tinted with a short label. Clicking a day marks it
 * selected so the caller can open the full day with its schedule.
 */
export function MonthCalendar({
  events,
  tasks = [],
  selectedDay,
  onSelectDay,
}: {
  events: CalendarEvent[]
  tasks?: Task[]
  selectedDay: Date | null
  onSelectDay: (date: Date) => void
}): JSX.Element {
  const { t, i18n } = useTranslation()
  const locale = i18n.language?.startsWith('en') ? 'en-US' : 'ru-RU'
  const today = new Date()
  const [cursor, setCursor] = useState({ year: today.getFullYear(), month: today.getMonth() })

  const byDay = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>()
    for (const event of events) {
      const date = new Date(event.starts_at)
      if (Number.isNaN(date.getTime())) {
        continue
      }
      const key = dayKey(date)
      const bucket = map.get(key)
      if (bucket) {
        bucket.push(event)
      } else {
        map.set(key, [event])
      }
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.starts_at.localeCompare(b.starts_at))
    }
    return map
  }, [events])

  const tasksByDay = useMemo(() => {
    const map = new Map<string, Task[]>()
    for (const task of tasks) {
      if (!task.due_at) {
        continue
      }
      const date = new Date(task.due_at)
      if (Number.isNaN(date.getTime())) {
        continue
      }
      const key = dayKey(date)
      const bucket = map.get(key)
      if (bucket) {
        bucket.push(task)
      } else {
        map.set(key, [task])
      }
    }
    for (const list of map.values()) {
      list.sort((a, b) => (a.due_at ?? '').localeCompare(b.due_at ?? ''))
    }
    return map
  }, [tasks])

  const weekdayLabels = useMemo(() => {
    const formatter = new Intl.DateTimeFormat(locale, { weekday: 'short' })
    const monday = new Date(2024, 0, 1) // 2024-01-01 is a Monday
    return Array.from({ length: 7 }, (_, index) => {
      const date = new Date(monday)
      date.setDate(monday.getDate() + index)
      return formatter.format(date)
    })
  }, [locale])

  const fullDateFormatter = useMemo(
    () => new Intl.DateTimeFormat(locale, { dateStyle: 'full' }),
    [locale],
  )

  const monthLabel = useMemo(
    () =>
      new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric' }).format(
        new Date(cursor.year, cursor.month, 1),
      ),
    [locale, cursor.year, cursor.month],
  )

  const gridStart = startOfGrid(cursor.year, cursor.month)
  const days = Array.from({ length: 42 }, (_, index) => {
    const date = new Date(gridStart)
    date.setDate(gridStart.getDate() + index)
    return date
  })

  function shift(delta: number): void {
    setCursor((current) => {
      const next = new Date(current.year, current.month + delta, 1)
      return { year: next.getFullYear(), month: next.getMonth() }
    })
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => shift(-1)}
          aria-label={t('assistant.prevMonth')}
        >
          <ChevronLeftIcon className="h-4 w-4" />
        </Button>
        <p className="min-w-0 flex-1 text-center text-sm font-semibold capitalize text-content">
          {monthLabel}
        </p>
        <Button
          variant="ghost"
          size="icon"
          onClick={() => shift(1)}
          aria-label={t('assistant.nextMonth')}
        >
          <ChevronLeftIcon className="h-4 w-4 rotate-180" />
        </Button>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setCursor({ year: today.getFullYear(), month: today.getMonth() })}
        >
          {t('assistant.today')}
        </Button>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-medium uppercase tracking-wide text-content-muted">
        {weekdayLabels.map((label) => (
          <div key={label} className="py-1">
            {label}
          </div>
        ))}
      </div>

      <div className="grid grid-cols-7 gap-1">
        {days.map((date) => {
          const key = dayKey(date)
          const inMonth = date.getMonth() === cursor.month
          const isToday = key === dayKey(today)
          const isSelected = selectedDay ? key === dayKey(selectedDay) : false
          const holiday = holidayFor(date)
          const dayEvents = byDay.get(key) ?? []
          const dayTasks = tasksByDay.get(key) ?? []
          const entries = [
            ...dayEvents.map((event) => ({
              id: `e-${event.id}`,
              label: event.title,
              kind: 'event' as const,
            })),
            ...dayTasks.map((task) => ({
              id: `t-${task.id}`,
              label: task.title,
              kind: 'task' as const,
            })),
          ]
          return (
            <button
              key={key}
              type="button"
              onClick={() => onSelectDay(date)}
              className={cn(
                'flex min-h-[78px] flex-col items-stretch rounded-xl border p-1.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                inMonth
                  ? 'border-line bg-surface/50 hover:border-accent/40 hover:bg-surface'
                  : 'border-transparent bg-transparent text-content-muted/50',
                holiday && inMonth
                  ? 'border-warning/40 bg-warning/[0.12] hover:border-warning/60'
                  : '',
                isSelected
                  ? 'border-accent bg-accent/10 ring-1 ring-accent/50'
                  : '',
              )}
              aria-label={
                holiday
                  ? `${fullDateFormatter.format(date)}, ${holiday.fullName}`
                  : fullDateFormatter.format(date)
              }
            >
              <span
                className={cn(
                  'mb-1 inline-flex h-5 w-5 items-center justify-center rounded-full text-[11px] tabular-nums',
                  isToday ? 'bg-accent text-ink-950 font-semibold' : 'text-content-muted',
                )}
              >
                {date.getDate()}
              </span>
              <span className="space-y-0.5">
                {holiday && inMonth ? (
                  <span
                    className="block px-1 text-[9px] font-medium leading-3 text-warning line-clamp-2"
                    title={holiday.fullName}
                  >
                    {holiday.name}
                  </span>
                ) : null}
                {entries.slice(0, 2).map((entry) => (
                  <span
                    key={entry.id}
                    className={cn(
                      'block truncate rounded px-1 py-0.5 text-[10px] leading-4',
                      entry.kind === 'event'
                        ? 'bg-accent/15 text-accent-soft'
                        : 'bg-amber-400/15 text-amber-200',
                    )}
                    title={entry.label}
                  >
                    {entry.kind === 'task' ? '☐ ' : ''}
                    {entry.label}
                  </span>
                ))}
                {entries.length > 2 ? (
                  <span className="block px-1 text-[10px] text-content-muted">
                    +{entries.length - 2}
                  </span>
                ) : null}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}