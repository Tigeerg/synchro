import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { assistantApi } from '../../api/endpoints'
import { CheckIcon } from '../ui/Icons'

/**
 * Sidebar entry for the assistant's "Сегодня" summary: tasks due/overdue today
 * and the day's events. Best-effort — a failed fetch simply hides the counts.
 */
export function AssistantTodayWidget({ onNavigate }: { onNavigate?: () => void }): JSX.Element {
  const { t } = useTranslation()
  const [counts, setCounts] = useState<{ tasks: number; events: number } | null>(null)

  useEffect(() => {
    let alive = true
    assistantApi
      .agendaToday()
      .then((agenda) => {
        if (alive) {
          setCounts({
            tasks: agenda.tasks_today.length + agenda.tasks_overdue.length,
            events: agenda.events_today.length,
          })
        }
      })
      .catch(() => {
        // Best effort: keep the link without counts.
      })
    return () => {
      alive = false
    }
  }, [])

  return (
    <Link
      to="/assistant"
      onClick={onNavigate}
      className="flex items-center gap-2 rounded-xl border border-line bg-surface/60 px-3 py-2 transition-colors hover:border-accent/40 hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
    >
      <CheckIcon className="h-4 w-4 shrink-0 text-accent-soft" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium text-content">{t('assistant.title')}</span>
        {counts ? (
          <span className="block truncate text-[11px] text-content-muted">
            {t('tasks.todayWidget', { tasks: counts.tasks, events: counts.events })}
          </span>
        ) : null}
      </span>
    </Link>
  )
}
