import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { CalendarEvent, Task } from '../../api/types'
import { holidayFor } from '../../lib/holidays'
import { Button } from '../ui/Button'
import { CloseIcon, PlusIcon } from '../ui/Icons'

function formatTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

/**
 * Full single day with its schedule: every event of that day sorted by time,
 * plus a New-event button prefilled for the date. The caller keeps it open
 * for the selected day.
 */
export function DayView({
  date,
  events,
  tasks = [],
  onCompleteTask,
  onNewEvent,
  onClose,
}: {
  date: Date
  events: CalendarEvent[]
  tasks?: Task[]
  onCompleteTask?: (task: Task) => void
  onNewEvent: () => void
  onClose: () => void
}): JSX.Element {
  const { t, i18n } = useTranslation()
  const locale = i18n.language?.startsWith('en') ? 'en-US' : 'ru-RU'
  const holiday = holidayFor(date)

  const dayEvents = useMemo(
    () => [...events].sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
    [events],
  )
  const dayTasks = useMemo(
    () => [...tasks].sort((a, b) => (a.due_at ?? '').localeCompare(b.due_at ?? '')),
    [tasks],
  )

  return (
    <div className="rounded-2xl border border-line bg-surface/40 p-4">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-base font-semibold capitalize text-content">
            {new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'long' }).format(
              date,
            )}
          </h3>
          {holiday ? (
            <span
              className="mt-0.5 inline-block rounded-full bg-warning/15 px-2 py-0.5 text-[11px] font-medium text-warning"
              title={holiday.fullName}
            >
              {holiday.fullName}
            </span>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Button
            variant="secondary"
            size="sm"
            icon={<PlusIcon className="h-4 w-4" />}
            onClick={onNewEvent}
          >
            {t('tasks.newEvent')}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label={t('assistant.closeDay')}
          >
            <CloseIcon className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {dayEvents.length > 0 ? (
        <ul className="space-y-2">
          {dayEvents.map((event) => (
            <li key={event.id} className="flex items-baseline gap-3 rounded-xl bg-accent/[0.06] px-3 py-2.5">
              <span className="w-12 shrink-0 text-xs tabular-nums text-content-muted">
                {formatTime(event.starts_at)}
              </span>
              <div className="min-w-0">
                <p className="text-sm font-medium text-content">{event.title}</p>
                {event.location ? (
                  <p className="mt-0.5 text-[11px] text-content-muted">{event.location}</p>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      {dayTasks.length > 0 ? (
        <div className="mt-3 space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
            {t('tasks.tasksToday')}
          </h4>
          <ul className="space-y-2">
            {dayTasks.map((task) => (
              <li
                key={task.id}
                className="flex items-start gap-3 rounded-xl bg-amber-400/[0.08] px-3 py-2.5"
              >
                <input
                  type="checkbox"
                  checked={task.status === 'done'}
                  onChange={() => onCompleteTask?.(task)}
                  className="mt-1 h-4 w-4 shrink-0 accent-accent"
                  aria-label={t('tasks.complete')}
                />
                <div className="min-w-0">
                  <p
                    className={
                      task.status === 'done'
                        ? 'text-sm text-content-muted line-through'
                        : 'text-sm font-medium text-content'
                    }
                  >
                    {task.title}
                  </p>
                  <p className="mt-0.5 text-[11px] text-content-muted">
                    {task.due_at ? `${formatTime(task.due_at)} · ` : ''}
                    {t(`tasks.priority.${task.priority}`)}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {dayEvents.length === 0 && dayTasks.length === 0 ? (
        <p className="text-sm text-content-muted">{t('assistant.emptyDaySchedule')}</p>
      ) : null}
    </div>
  )
}