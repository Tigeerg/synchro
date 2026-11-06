import { useTranslation } from 'react-i18next'
import type { StreamToolEvent } from '../../api/types'
import { cn } from '../../lib/cn'
import { useWorkspace } from '../../workspace/WorkspaceContext'

export function ToolActivity({ event }: { event: StreamToolEvent }): JSX.Element {
  const { t } = useTranslation()
  const { skills } = useWorkspace()
  const skill = skills.find((item) => item.key === event.skill)
  const name = skill?.name ?? event.skill
  const label =
    event.status === 'running'
      ? t('tool.running', { name })
      : event.status === 'ok'
        ? t('tool.done', { name })
        : t('tool.error', { name })

  return (
    <div
      role="status"
      aria-live="polite"
      className="mb-2 flex min-w-0 items-center gap-2 rounded-lg border border-white/[0.14] bg-white/[0.05] px-2.5 py-1.5 text-xs text-slate-400"
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-1.5 w-1.5 shrink-0 rounded-full',
          event.status === 'running' && 'animate-pulse bg-accent-soft',
          event.status === 'ok' && 'bg-mint',
          event.status === 'error' && 'bg-red-400',
        )}
      />
      <span className="truncate">{label}</span>
      {event.status !== 'running' && event.summary ? (
        <span className="truncate text-slate-400">— {event.summary}</span>
      ) : null}
    </div>
  )
}
